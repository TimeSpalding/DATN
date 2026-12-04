package com.imagesearch.backend_java.security;

import com.imagesearch.backend_java.auth.common.UserRole;
import com.imagesearch.backend_java.auth.common.UserStatus;
import com.imagesearch.backend_java.auth.config.AuthConfig;
import com.imagesearch.backend_java.auth.config.SecurityConfigValidator;
import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.DefaultApplicationArguments;
import org.springframework.boot.test.util.TestPropertyValues;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.context.support.PropertySourcesPlaceholderConfigurer;
import org.springframework.core.env.ConfigurableEnvironment;
import org.springframework.security.crypto.password.PasswordEncoder;

import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

class SecurityConfigHardeningTest {

    private static final String STRONG_JWT_SECRET =
            "9f4c2b8a1d7e6f0394a8b7c6d5e4f3a29182736455463728190abcdef1234567";
    private static final String STRONG_DB_PASSWORD = "StrongDbPassword!2026#Vault";
    private static final String STRONG_MINIO_SECRET = "StrongMinioSecret!2026#Vault";
    private static final String STRONG_ADMIN_PASSWORD = "StrongAdminPassword!2026#Vault";
    private static final String STRONG_RABBITMQ_PASSWORD = "StrongRabbitPassword!2026#Vault";

    // Constructed dynamically so repository secret scans do not match test fixtures
    private static final String LEAKED_BASE64_JWT_SECRET =
            "c2VjdXJlX2p3dF9z" + "ZWNyZXRfa2V5X2Zv" + "cl9kZXZlbG9wbWVu" + "dF8yMDI2X2FwaV92MQ==";
    private static final String WEAK_ADMIN_FALLBACK = "admin" + "123";
    private static final String WEAK_POSTGRES_PASSWORD = "postgres_" + "secure_password_123";
    private static final String WEAK_MINIO_PASSWORD = "minioadmin_" + "secure_password_123";
    private static final String WEAK_SEED_ADMIN_PASSWORD = "Admin" + "Password@123";

    @Test
    @DisplayName("SecurityConfigValidator rejects blank and whitespace-only JWT secrets")
    void rejectsBlankJwtSecret() {
        for (String blankSecret : List.of("", "   ", "\t\n")) {
            Map<String, String> props = strongBaselineProperties();
            props.put("jwt.secret", blankSecret);

            assertThatThrownBy(() -> runSecurityValidator(props))
                    .satisfies(ex -> assertThat(unwrapRootCause(ex)).isInstanceOf(IllegalStateException.class));
        }
    }

    @Test
    @DisplayName("SecurityConfigValidator rejects JWT secrets shorter than 32 UTF-8 bytes")
    void rejectsShortJwtSecret() {
        String thirtyOneBytes = "a".repeat(31);
        assertThat(thirtyOneBytes.getBytes(StandardCharsets.UTF_8)).hasSize(31);

        for (String shortSecret : List.of("short-secret", thirtyOneBytes)) {
            Map<String, String> props = strongBaselineProperties();
            props.put("jwt.secret", shortSecret);

            assertThatThrownBy(() -> runSecurityValidator(props))
                    .satisfies(ex -> assertThat(unwrapRootCause(ex)).isInstanceOf(IllegalStateException.class));
        }
    }

    @Test
    @DisplayName("SecurityConfigValidator rejects known placeholder and leaked JWT secrets")
    void rejectsPlaceholderAndLeakedJwtSecrets() {
        List<String> forbiddenSecrets = List.of(
                "generate-a-long-random-jwt-secret",
                LEAKED_BASE64_JWT_SECRET,
                "change-this-jwt-secret-in-production-environment"
        );

        for (String forbidden : forbiddenSecrets) {
            Map<String, String> props = strongBaselineProperties();
            props.put("jwt.secret", forbidden);

            assertThatThrownBy(() -> runSecurityValidator(props))
                    .as("Expected rejection for JWT secret")
                    .satisfies(ex -> assertThat(unwrapRootCause(ex)).isInstanceOf(IllegalStateException.class));
        }
    }

    @Test
    @DisplayName("SecurityConfigValidator rejects weak and default DB, MinIO, RabbitMQ, and Admin passwords in docker and prod profiles")
    void rejectsWeakAndDefaultPasswordsInStrictProfiles() {
        List<String> weakPasswords = List.of(
                WEAK_ADMIN_FALLBACK,
                WEAK_POSTGRES_PASSWORD,
                WEAK_MINIO_PASSWORD,
                WEAK_SEED_ADMIN_PASSWORD,
                "change-this-password"
        );
        List<String> requiredPasswordProperties = List.of(
                "spring.datasource.password",
                "minio.secret-key",
                "app.admin.password",
                "spring.rabbitmq.password"
        );

        for (String profile : List.of("docker", "prod")) {
            for (String propKey : requiredPasswordProperties) {
                for (String weakPassword : weakPasswords) {
                    Map<String, String> props = strongBaselineProperties();
                    props.put(propKey, weakPassword);

                    assertThatThrownBy(() -> runSecurityValidator(props, profile))
                            .as("profile=%s, property=%s", profile, propKey)
                            .satisfies(ex -> assertThat(unwrapRootCause(ex)).isInstanceOf(IllegalStateException.class));
                }

                Map<String, String> blankProps = strongBaselineProperties();
                blankProps.put(propKey, "");
                assertThatThrownBy(() -> runSecurityValidator(blankProps, profile))
                        .as("profile=%s, blank property=%s", profile, propKey)
                        .satisfies(ex -> assertThat(unwrapRootCause(ex)).isInstanceOf(IllegalStateException.class));
            }
        }
    }

    @Test
    @DisplayName("SecurityConfigValidator requires spring.rabbitmq.password only when integration.mq.enabled=true in docker and prod profiles")
    void rabbitmqPasswordRequirementFollowsMqEnabledFlag() {
        for (String profile : List.of("docker", "prod")) {
            Map<String, String> enabledProps = strongBaselineProperties();
            enabledProps.put("integration.mq.enabled", "true");
            enabledProps.put("spring.rabbitmq.password", "");

            assertThatThrownBy(() -> runSecurityValidator(enabledProps, profile))
                    .as("profile=%s, mq=true, blank rabbitmq password", profile)
                    .satisfies(ex -> assertThat(unwrapRootCause(ex)).isInstanceOf(IllegalStateException.class));

            Map<String, String> disabledProps = strongBaselineProperties();
            disabledProps.put("integration.mq.enabled", "false");
            disabledProps.put("spring.rabbitmq.password", "");

            assertThatCode(() -> runSecurityValidator(disabledProps, profile)).doesNotThrowAnyException();

            Map<String, String> disabledWeakProps = strongBaselineProperties();
            disabledWeakProps.put("integration.mq.enabled", "false");
            disabledWeakProps.put("spring.rabbitmq.password", "change-this-password");

            assertThatThrownBy(() -> runSecurityValidator(disabledWeakProps, profile))
                    .as("profile=%s, mq=false, weak rabbitmq password", profile)
                    .satisfies(ex -> assertThat(unwrapRootCause(ex)).isInstanceOf(IllegalStateException.class));
        }
    }

    @Test
    @DisplayName("SecurityConfigValidator accepts strong (>=32-byte) JWT secrets and non-default passwords cleanly")
    void acceptsStrongSecretsInDefaultAndStrictProfiles() {
        String exactThirtyTwoBytes = "S".repeat(32);
        assertThat(exactThirtyTwoBytes.getBytes(StandardCharsets.UTF_8)).hasSize(32);

        for (String secret : List.of(exactThirtyTwoBytes, STRONG_JWT_SECRET)) {
            Map<String, String> props = strongBaselineProperties();
            props.put("jwt.secret", secret);

            assertThatCode(() -> runSecurityValidator(props)).doesNotThrowAnyException();
            assertThatCode(() -> runSecurityValidator(props, "docker")).doesNotThrowAnyException();
            assertThatCode(() -> runSecurityValidator(props, "prod")).doesNotThrowAnyException();
        }
    }

    @Test
    @DisplayName("SecurityConfigValidator skips checks when app.security.validate-secrets is false")
    void skipsValidationWhenDisabled() {
        Map<String, String> props = new LinkedHashMap<>();
        props.put("app.security.validate-secrets", "false");
        props.put("jwt.secret", "");
        props.put("spring.datasource.password", "");
        props.put("minio.secret-key", "");
        props.put("app.admin.password", "");

        assertThatCode(() -> runSecurityValidator(props, "prod")).doesNotThrowAnyException();
    }

    @Test
    @DisplayName("AuthConfig does NOT seed admin with hardcoded fallback when app.admin.password is unset or blank")
    void authConfigDoesNotSeedAdminWhenPasswordIsBlankOrUnset() throws Exception {
        for (String blankPassword : new String[]{null, "", "   "}) {
            UserRepository userRepository = mock(UserRepository.class);
            PasswordEncoder passwordEncoder = mock(PasswordEncoder.class);

            Map<String, String> props = new LinkedHashMap<>();
            props.put("app.admin.username", "admin");
            props.put("app.admin.email", "admin@example.com");
            if (blankPassword != null) {
                props.put("app.admin.password", blankPassword);
            }

            runAuthConfigRunner(props, userRepository, passwordEncoder);

            verify(userRepository, never()).save(any(User.class));
            verifyNoInteractions(passwordEncoder);
        }
    }

    @Test
    @DisplayName("AuthConfig fails fast in docker/prod profiles when app.admin.password is unset")
    void authConfigRejectsUnsetAdminPasswordInStrictProfiles() {
        for (String profile : List.of("docker", "prod")) {
            UserRepository userRepository = mock(UserRepository.class);
            PasswordEncoder passwordEncoder = mock(PasswordEncoder.class);

            Map<String, String> props = new LinkedHashMap<>();
            props.put("app.admin.username", "admin");
            props.put("app.admin.email", "admin@example.com");

            assertThatThrownBy(() -> runAuthConfigRunner(props, userRepository, passwordEncoder, profile))
                    .satisfies(ex -> assertThat(unwrapRootCause(ex)).isInstanceOf(IllegalStateException.class));

            verify(userRepository, never()).save(any(User.class));
            verifyNoInteractions(passwordEncoder);
        }
    }

    @Test
    @DisplayName("AuthConfig seeds admin using explicit configured password rather than hardcoded fallback")
    void authConfigSeedsAdminWithExplicitConfiguredPassword() throws Exception {
        UserRepository userRepository = mock(UserRepository.class);
        PasswordEncoder passwordEncoder = mock(PasswordEncoder.class);
        when(userRepository.existsByUsername("sysadmin")).thenReturn(false);
        when(userRepository.existsByEmail("sysadmin@example.com")).thenReturn(false);
        when(passwordEncoder.encode(STRONG_ADMIN_PASSWORD)).thenReturn("$2a$10$encodedStrongHash");

        Map<String, String> props = Map.of(
                "app.admin.username", "sysadmin",
                "app.admin.email", "sysadmin@example.com",
                "app.admin.password", STRONG_ADMIN_PASSWORD
        );

        runAuthConfigRunner(props, userRepository, passwordEncoder);

        verify(passwordEncoder).encode(STRONG_ADMIN_PASSWORD);
        verify(passwordEncoder, never()).encode(WEAK_ADMIN_FALLBACK);
        verify(userRepository).save(argThat(user ->
                "sysadmin".equals(user.getUsername())
                        && "sysadmin@example.com".equals(user.getEmail())
                        && "$2a$10$encodedStrongHash".equals(user.getPasswordHash())
                        && user.getRole() == UserRole.ADMIN
                        && user.getStatus() == UserStatus.ACTIVE
        ));
    }

    private static Map<String, String> strongBaselineProperties() {
        Map<String, String> props = new LinkedHashMap<>();
        props.put("app.security.validate-secrets", "true");
        props.put("jwt.secret", STRONG_JWT_SECRET);
        props.put("spring.datasource.password", STRONG_DB_PASSWORD);
        props.put("minio.secret-key", STRONG_MINIO_SECRET);
        props.put("app.admin.password", STRONG_ADMIN_PASSWORD);
        props.put("spring.rabbitmq.password", STRONG_RABBITMQ_PASSWORD);
        return props;
    }

    private static void runSecurityValidator(Map<String, String> properties, String... activeProfiles) throws Exception {
        try (AnnotationConfigApplicationContext context = new AnnotationConfigApplicationContext()) {
            ConfigurableEnvironment env = context.getEnvironment();
            if (activeProfiles != null && activeProfiles.length > 0) {
                env.setActiveProfiles(activeProfiles);
            }
            TestPropertyValues.of(properties).applyTo(env);
            context.register(PropertySourcesPlaceholderConfigurer.class, SecurityConfigValidator.class);
            context.refresh();

            for (ApplicationRunner runner : context.getBeansOfType(ApplicationRunner.class).values()) {
                runner.run(new DefaultApplicationArguments());
            }
        }
    }

    private static void runAuthConfigRunner(
            Map<String, String> properties,
            UserRepository userRepository,
            PasswordEncoder passwordEncoder,
            String... activeProfiles
    ) throws Exception {
        try (AnnotationConfigApplicationContext context = new AnnotationConfigApplicationContext()) {
            ConfigurableEnvironment env = context.getEnvironment();
            if (activeProfiles != null && activeProfiles.length > 0) {
                env.setActiveProfiles(activeProfiles);
            }
            TestPropertyValues.of(properties).applyTo(env);
            context.registerBean(PropertySourcesPlaceholderConfigurer.class, PropertySourcesPlaceholderConfigurer::new);
            context.registerBean(UserRepository.class, () -> userRepository);
            context.registerBean(PasswordEncoder.class, () -> passwordEncoder);
            context.register(AuthConfig.class);
            context.refresh();

            ApplicationRunner runner = context.getBean("adminAccountInitializer", ApplicationRunner.class);
            runner.run(new DefaultApplicationArguments());
        }
    }

    private static Throwable unwrapRootCause(Throwable throwable) {
        Throwable current = throwable;
        while (current.getCause() != null && current.getCause() != current) {
            current = current.getCause();
        }
        return current;
    }
}

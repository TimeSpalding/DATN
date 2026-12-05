package com.imagesearch.backend_java.auth.config;

import com.imagesearch.backend_java.auth.common.UserRole;
import com.imagesearch.backend_java.auth.common.UserStatus;
import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;
import org.springframework.security.crypto.password.PasswordEncoder;

@Configuration
@RequiredArgsConstructor
@Slf4j(topic = "AUTH-APP-CONFIG")
public class AuthConfig {
    private final PasswordEncoder passwordEncoder;

    @Autowired(required = false)
    private Environment environment;

    @Value("${app.admin.username:}")
    private String adminUsername;

    @Value("${app.admin.email:}")
    private String adminEmail;

    @Value("${app.admin.password:}")
    private String adminPassword;

    @Bean
    public ApplicationRunner adminAccountInitializer(UserRepository userRepository) {
        return args -> createAdminAccountIfMissing(userRepository, environment);
    }

    public void createAdminAccountIfMissing(UserRepository userRepository, Environment env) {
        if (isBlank(adminUsername) || isBlank(adminEmail) || isBlank(adminPassword)) {
            if (env != null && env.acceptsProfiles(Profiles.of("docker", "prod"))) {
                throw new IllegalStateException(
                        "app.admin.username, app.admin.email, and app.admin.password must be configured in docker/prod profiles"
                );
            }
            log.warn("Skipped admin account seeding because app.admin.username, app.admin.email, or app.admin.password is not configured.");
            return;
        }

        if (userRepository.existsByUsername(adminUsername)) {
            log.info("Admin account already exists, username={}", adminUsername);
            return;
        }

        if (userRepository.existsByEmail(adminEmail)) {
            log.warn("Skipped admin account creation because email already exists, email={}", adminEmail);
            return;
        }

        User admin = User.builder()
                .username(adminUsername)
                .email(adminEmail)
                .passwordHash(passwordEncoder.encode(adminPassword))
                .role(UserRole.ADMIN)
                .status(UserStatus.ACTIVE)
                .build();

        userRepository.save(admin);
        log.info("Initial admin account has been created, username={}", adminUsername);
    }

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }
}

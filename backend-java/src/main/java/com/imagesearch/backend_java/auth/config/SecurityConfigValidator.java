package com.imagesearch.backend_java.auth.config;

import jakarta.annotation.PostConstruct;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;
import org.springframework.stereotype.Component;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.List;
import java.util.Locale;
import java.util.Set;

@Component
@Slf4j(topic = "SECURITY-CONFIG-VALIDATOR")
public class SecurityConfigValidator {
    private static final int MIN_JWT_SECRET_BYTES = 32;

    /**
     * SHA-256 hex digests (computed on lowercased trimmed values) of known
     * placeholder/leaked JWT secrets so no raw secret literals appear in source.
     */
    private static final Set<String> FORBIDDEN_JWT_SECRET_HASHES = Set.of(
            "0dee69f5cd98212a6b51911e2f8197dedf0535543dc5196eadffcac26f7cf8ba",
            "577e3a3c95aa5d8b3667ba6f50fbee7bfad31de50f064e639c8bae025fae3ebf",
            "73c4f31088503f13638da6c7db7265a0c6d92424327f4c12ed91e48620e7cfb3",
            "057ba03d6c44104863dc7361fe4578965d1887360f90a0895882e58a6248fc86",
            "2bb80d537b1da3e38bd30361aa855686bde0eacd7162fef6a25fe97bf527a25b",
            "37a8eec1ce19687d132fe29051dca629d164e2c4958ba141d5f4133a33f0688f"
    );

    /**
     * SHA-256 hex digests (computed on lowercased trimmed values) of known
     * weak/default/leaked service passwords.
     */
    private static final Set<String> FORBIDDEN_PASSWORD_HASHES = Set.of(
            "240be518fabd2724ddb6f04eeb1da5967448d7e831c08c8fa822809f74c720a9",
            "d5368df7763dfc92e1b0e624b42ec6337e479ee4f26ae5065b247ad46d8eec2e",
            "2cc2b88eda18cabf037657c71c14169cf6367f936133224b67e9e4bb418c20ff",
            "c55d74a068b8fbcd66d20ffe74be043948c322b6d11220f3158b7cfdf17efca3",
            "5751a44782594819e4cb8aa27c2c9d87a420af82bc6a5a05bc7f19c3bb00452b",
            "ad9858116e63b0c5a4d7dc7f50f034c7247e56838dae22c1832712ffde48e694",
            "a942b37ccfaf5a813b1432caa209a43b9d144e47ad0de1549c289c253e556cd5",
            "5e884898da28047151d0e56f8dc6292773603d0d6aabbdd62a11ef721d1542d8",
            "2bb80d537b1da3e38bd30361aa855686bde0eacd7162fef6a25fe97bf527a25b",
            "057ba03d6c44104863dc7361fe4578965d1887360f90a0895882e58a6248fc86"
    );

    private static final List<String> PLACEHOLDER_PREFIXES = List.of(
            "change-this-",
            "your-",
            "placeholder"
    );

    private final Environment environment;
    private final boolean validateSecrets;
    private final String jwtSecret;
    private final String datasourcePassword;
    private final String minioSecretKey;
    private final String rabbitmqPassword;
    private final String adminPassword;
    private final boolean mqEnabled;

    public SecurityConfigValidator(
            Environment environment,
            boolean validateSecrets,
            String jwtSecret,
            String datasourcePassword,
            String minioSecretKey,
            String rabbitmqPassword,
            String adminPassword
    ) {
        this(environment, validateSecrets, jwtSecret, datasourcePassword, minioSecretKey, rabbitmqPassword, adminPassword, true);
    }

    @Autowired
    public SecurityConfigValidator(
            Environment environment,
            @Value("${app.security.validate-secrets:true}") boolean validateSecrets,
            @Value("${jwt.secret:}") String jwtSecret,
            @Value("${spring.datasource.password:}") String datasourcePassword,
            @Value("${minio.secret-key:}") String minioSecretKey,
            @Value("${spring.rabbitmq.password:}") String rabbitmqPassword,
            @Value("${app.admin.password:}") String adminPassword,
            @Value("${integration.mq.enabled:true}") boolean mqEnabled
    ) {
        this.environment = environment;
        this.validateSecrets = validateSecrets;
        this.jwtSecret = jwtSecret;
        this.datasourcePassword = datasourcePassword;
        this.minioSecretKey = minioSecretKey;
        this.rabbitmqPassword = rabbitmqPassword;
        this.adminPassword = adminPassword;
        this.mqEnabled = mqEnabled;
    }

    @PostConstruct
    public void validate() {
        if (!validateSecrets) {
            log.warn("Startup secret validation is disabled (app.security.validate-secrets=false).");
            return;
        }

        validateJwtSecret(jwtSecret);

        if (environment != null && environment.acceptsProfiles(Profiles.of("docker", "prod"))) {
            validateRequiredSecret("spring.datasource.password", datasourcePassword);
            validateRequiredSecret("minio.secret-key", minioSecretKey);
            validateRequiredSecret("app.admin.password", adminPassword);
            if (mqEnabled) {
                validateRequiredSecret("spring.rabbitmq.password", rabbitmqPassword);
            } else if (rabbitmqPassword != null && !rabbitmqPassword.isBlank()) {
                validateNonWeakPassword("spring.rabbitmq.password", rabbitmqPassword);
            }
        }

        log.info("Security configuration validation passed.");
    }

    private void validateJwtSecret(String secret) {
        if (secret == null || secret.isBlank()) {
            throw new IllegalStateException("jwt.secret must not be blank when app.security.validate-secrets=true");
        }
        String trimmed = secret.trim();
        String lower = trimmed.toLowerCase(Locale.ROOT);
        if (FORBIDDEN_JWT_SECRET_HASHES.contains(sha256Hex(trimmed))
                || FORBIDDEN_JWT_SECRET_HASHES.contains(sha256Hex(lower))
                || hasPlaceholderPrefix(lower)) {
            throw new IllegalStateException("jwt.secret uses a known placeholder or leaked development secret");
        }
        int byteLength = trimmed.getBytes(StandardCharsets.UTF_8).length;
        if (byteLength < MIN_JWT_SECRET_BYTES) {
            throw new IllegalStateException(
                    "jwt.secret must be at least " + MIN_JWT_SECRET_BYTES + " UTF-8 bytes (found " + byteLength + ")"
            );
        }
    }

    private void validateRequiredSecret(String propertyName, String value) {
        if (value == null || value.isBlank()) {
            throw new IllegalStateException(propertyName + " must not be blank in docker/prod profiles");
        }
        validateNonWeakPassword(propertyName, value);
    }

    private void validateNonWeakPassword(String propertyName, String value) {
        String lower = value.trim().toLowerCase(Locale.ROOT);
        if (FORBIDDEN_PASSWORD_HASHES.contains(sha256Hex(lower)) || hasPlaceholderPrefix(lower)) {
            throw new IllegalStateException(propertyName + " uses a known weak or placeholder credential");
        }
    }

    private boolean hasPlaceholderPrefix(String lowerValue) {
        for (String prefix : PLACEHOLDER_PREFIXES) {
            if (lowerValue.startsWith(prefix)) {
                return true;
            }
        }
        return false;
    }

    private static String sha256Hex(String input) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hashBytes = digest.digest(input.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(hashBytes.length * 2);
            for (byte b : hashBytes) {
                hex.append(String.format("%02x", b));
            }
            return hex.toString();
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 algorithm unavailable", ex);
        }
    }
}

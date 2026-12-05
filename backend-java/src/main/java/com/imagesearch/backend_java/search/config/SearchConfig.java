package com.imagesearch.backend_java.search.config;

import jakarta.annotation.PostConstruct;
import lombok.Getter;
import lombok.Setter;
import okhttp3.MediaType;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.context.annotation.Configuration;

import java.util.Set;

@Getter
@Setter
@Configuration
@ConfigurationProperties(prefix = "app.search")
public class SearchConfig {
    private final String imageEmbeddingPath = "/api/v1/embeddings/image";
    private final String textEmbeddingPath = "/api/v1/embeddings/text";
    private final String composedEmbeddingPath = "/api/v1/embeddings/composed";
    private final String composedSearchPath = "/api/v1/search/composed";
    private final String imageSearchPath     = "/api/v1/search/by-image";
    private final String imageByIdSearchPath = "/api/v1/search/by-image-id";
    private final String textSearchPath      = "/api/v1/search/by-text";
    private final long maxImageSizeBytes = 10 * 1024 * 1024;
    private final int defaultSearchLimit = 20;
    private final int defaultPage = 0;
    private final int defaultPageSize = 20;
    private int maxPageSize = 100;
    private int maxSearchLimit = 500;
    private int maxRerankWindow = 200;
    private final Set<String> supportedImageTypes = Set.of("image/jpeg", "image/png", "image/webp");
    private final MediaType jsonMediaType = MediaType.parse("application/json; charset=utf-8");

    @PostConstruct
    public void validateBounds() {
        if (maxPageSize < 1) {
            throw new IllegalStateException("app.search.max-page-size must be >= 1");
        }
        if (maxSearchLimit < 1) {
            throw new IllegalStateException("app.search.max-search-limit must be >= 1");
        }
        if (maxRerankWindow < 1) {
            throw new IllegalStateException("app.search.max-rerank-window must be >= 1");
        }
        if (maxPageSize > maxSearchLimit) {
            throw new IllegalStateException("app.search.max-page-size must not exceed app.search.max-search-limit");
        }
    }
}

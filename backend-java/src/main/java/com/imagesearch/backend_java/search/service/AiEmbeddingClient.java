package com.imagesearch.backend_java.search.service;

import com.imagesearch.backend_java.config.RabbitMQConfig;
import com.imagesearch.backend_java.search.config.QdrantProperties;
import com.imagesearch.backend_java.search.config.SearchConfig;
import com.imagesearch.backend_java.search.dto.request.ComposedEmbeddingRequest;
import com.imagesearch.backend_java.search.dto.request.EmbeddingRequest;
import com.imagesearch.backend_java.search.dto.response.ComposedSearchDetails;
import com.imagesearch.backend_java.search.dto.response.EmbeddingResponse;
import com.imagesearch.backend_java.search.exception.SearchException;
import com.imagesearch.backend_java.search.network.OkHttpHelper;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.amqp.AmqpException;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Random;

@Slf4j(topic = "AI-EMBEDDING-CLIENT")
@Service
@RequiredArgsConstructor
public class AiEmbeddingClient {
    private final OkHttpHelper okHttpHelper;
    private final QdrantProperties qdrantProperties;
    private final SearchConfig searchConfig;
    private final RabbitTemplate rabbitTemplate;

    @Value("${integration.backend-ai.base-url:http://localhost:8000}")
    private String backendAiBaseUrl;

    @Value("${integration.backend-ai.mock-embedding:false}")
    private boolean mockEmbedding;

    @Value("${integration.mq.enabled:true}")
    private boolean mqEnabled;

    @Deprecated
    public List<Float> getImageEmbedding(EmbeddingRequest request) throws IOException {
        return getFullEmbeddingResponse(buildUrl(searchConfig.getImageEmbeddingPath()), request, "image:" + request.getStoragePath())
                .getEmbedding();
    }

    /**
     * Trả về toàn bộ EmbeddingResponse (embedding + filters dự đoán zero-shot)
     * cho ảnh truy vấn — dùng cho Image Search để áp Hard Filter vào Qdrant.
     */
    @Deprecated
    public EmbeddingResponse getImageEmbeddingResponse(EmbeddingRequest request) throws IOException {
        return getFullEmbeddingResponse(buildUrl(searchConfig.getImageEmbeddingPath()), request, "image:" + request.getStoragePath());
    }

    @Deprecated
    public EmbeddingResponse getTextEmbedding(String text) throws IOException {
        EmbeddingRequest request = EmbeddingRequest.builder()
                .type("text")
                .text(text)
                .build();
        return getFullEmbeddingResponse(buildUrl(searchConfig.getTextEmbeddingPath()), request, "text:" + text);
    }

    /**
     * Gọi backend-ai /api/v1/embeddings/composed để sinh composed embedding
     * từ ảnh gốc (kiểu dáng) + text mô tả điều chỉnh (màu, họa tiết...).
     */
    @Deprecated
    public EmbeddingResponse getComposedEmbedding(ComposedEmbeddingRequest composedRequest) throws IOException {
        if (mockEmbedding) {
            String seed = "composed:" + composedRequest.getModificationText();
            return EmbeddingResponse.builder()
                    .embedding(createMockEmbedding(seed))
                    .build();
        }
        EmbeddingResponse response = okHttpHelper.httpPost(
                buildUrl(searchConfig.getComposedEmbeddingPath()),
                null, composedRequest, EmbeddingResponse.class, null, null
        );
        if (response == null || response.getEmbedding() == null || response.getEmbedding().isEmpty()) {
            throw new IOException("Composed embedding response is empty");
        }
        return response;
    }

    /**
     * Composed search (legacy signature preserved for backward compatibility).
     */
    public ComposedSearchResult getComposedSearchResults(
            ComposedEmbeddingRequest composedRequest,
            int fetchLimit,
            Long excludedImageId
    ) throws IOException {
        return getComposedSearchResults(composedRequest, fetchLimit, 0, fetchLimit, excludedImageId);
    }

    /**
     * Composed search with canonical pagination parameters (offset, pageSize, limit).
     */
    public ComposedSearchResult getComposedSearchResults(
            ComposedEmbeddingRequest composedRequest,
            int limit,
            int offset,
            Integer pageSize,
            Long excludedImageId
    ) throws IOException {
        if (mqEnabled) {
            SearchRpcRequest rpcRequest = SearchRpcRequest.builder()
                    .action("composed")
                    .storagePath(composedRequest.getStoragePath())
                    .imageEmbedding(composedRequest.getImageEmbedding())
                    .modificationText(composedRequest.getModificationText())
                    .imageWeight(composedRequest.getImageWeight())
                    .includeClosest(composedRequest.isIncludeClosest())
                    .excludedImageId(excludedImageId)
                    .limit(limit)
                    .offset(offset)
                    .pageSize(pageSize)
                    .build();
            SearchRpcResponse rpcResponse = sendSearchRpc(rpcRequest);
            ComposedSearchResult result = new ComposedSearchResult();
            result.setResults(rpcResponse.getResults());
            result.setTotalElements(rpcResponse.getTotalElements());
            result.setOffset(rpcResponse.getOffset());
            result.setTargetAttributes(rpcResponse.getTargetAttributes());
            result.setTextKeys(rpcResponse.getTextKeys());
            result.setComposition(rpcResponse.getComposition());
            return result;
        }

        Map<String, Object> body = new LinkedHashMap<>();
        if (composedRequest.getImageEmbedding() != null) body.put("imageEmbedding", composedRequest.getImageEmbedding());
        if (composedRequest.getStoragePath() != null) body.put("storagePath", composedRequest.getStoragePath());
        body.put("modificationText", composedRequest.getModificationText());
        body.put("imageWeight", composedRequest.getImageWeight());
        body.put("includeClosest", composedRequest.isIncludeClosest());
        body.put("limit", limit);
        body.put("offset", offset);
        if (pageSize != null) body.put("pageSize", pageSize);
        if (excludedImageId != null) body.put("excludedImageId", excludedImageId);

        ComposedSearchResult result = okHttpHelper.httpPost(
                buildUrl(searchConfig.getComposedSearchPath()),
                null, body, ComposedSearchResult.class, null, null
        );
        if (result == null) {
            throw new IOException("ComposedSearch response is null");
        }
        return result;
    }

    /** Tìm kiếm bằng ảnh upload mới (legacy signature preserved). */
    public ImageSearchResult searchByImage(String storagePath, List<Float> imageEmbedding, int fetchLimit) throws IOException {
        return searchByImage(storagePath, imageEmbedding, fetchLimit, 0, fetchLimit, null);
    }

    /** Tìm kiếm bằng ảnh upload mới với phân trang canonical (offset, pageSize, limit). */
    public ImageSearchResult searchByImage(
            String storagePath,
            List<Float> imageEmbedding,
            int limit,
            int offset,
            Integer pageSize
    ) throws IOException {
        return searchByImage(storagePath, imageEmbedding, limit, offset, pageSize, null);
    }

    /** Tìm kiếm bằng ảnh upload mới với phân trang canonical và targetCategory tùy chọn. */
    public ImageSearchResult searchByImage(
            String storagePath,
            List<Float> imageEmbedding,
            int limit,
            int offset,
            Integer pageSize,
            String targetCategory
    ) throws IOException {
        if (mqEnabled) {
            SearchRpcRequest rpcRequest = SearchRpcRequest.builder()
                    .action("by_image")
                    .storagePath(storagePath)
                    .imageEmbedding(imageEmbedding)
                    .targetCategory(targetCategory)
                    .limit(limit)
                    .offset(offset)
                    .pageSize(pageSize)
                    .build();
            SearchRpcResponse rpcResponse = sendSearchRpc(rpcRequest);
            ImageSearchResult result = new ImageSearchResult();
            result.setResults(rpcResponse.getResults());
            result.setTotalElements(rpcResponse.getTotalElements());
            result.setOffset(rpcResponse.getOffset());
            result.setQueryAttributes(rpcResponse.getQueryAttributes());
            return result;
        }

        Map<String, Object> body = new LinkedHashMap<>();
        if (imageEmbedding != null) body.put("imageEmbedding", imageEmbedding);
        if (storagePath != null) body.put("storagePath", storagePath);
        if (targetCategory != null && !targetCategory.isBlank()) body.put("targetCategory", targetCategory);
        body.put("limit", limit);
        body.put("offset", offset);
        if (pageSize != null) body.put("pageSize", pageSize);
        ImageSearchResult result = okHttpHelper.httpPost(
                buildUrl(searchConfig.getImageSearchPath()), null, body, ImageSearchResult.class, null, null);
        if (result == null) throw new IOException("searchByImage response is null");
        return result;
    }

    /** Tìm ảnh tương tự theo imageId đã index (legacy signature preserved). */
    public ImageSearchResult searchByImageId(Long imageId, int fetchLimit) throws IOException {
        return searchByImageId(imageId, fetchLimit, 0, fetchLimit);
    }

    /** Tìm ảnh tương tự theo imageId với phân trang canonical (offset, pageSize, limit). */
    public ImageSearchResult searchByImageId(
            Long imageId,
            int limit,
            int offset,
            Integer pageSize
    ) throws IOException {
        if (mqEnabled) {
            SearchRpcRequest rpcRequest = SearchRpcRequest.builder()
                    .action("by_image_id")
                    .imageId(imageId)
                    .limit(limit)
                    .offset(offset)
                    .pageSize(pageSize)
                    .build();
            SearchRpcResponse rpcResponse = sendSearchRpc(rpcRequest);
            ImageSearchResult result = new ImageSearchResult();
            result.setResults(rpcResponse.getResults());
            result.setTotalElements(rpcResponse.getTotalElements());
            result.setOffset(rpcResponse.getOffset());
            result.setQueryAttributes(rpcResponse.getQueryAttributes());
            return result;
        }

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("imageId", imageId);
        body.put("limit", limit);
        body.put("offset", offset);
        if (pageSize != null) body.put("pageSize", pageSize);
        ImageSearchResult result = okHttpHelper.httpPost(
                buildUrl(searchConfig.getImageByIdSearchPath()), null, body, ImageSearchResult.class, null, null);
        if (result == null) throw new IOException("searchByImageId response is null");
        return result;
    }

    /** Text semantic search (legacy signature preserved). */
    public TextSearchResult searchByText(String query, int limit) throws IOException {
        return searchByText(query, limit, 0, limit);
    }

    /** Text semantic search với phân trang canonical (offset, pageSize, limit). */
    public TextSearchResult searchByText(
            String query,
            int limit,
            int offset,
            Integer pageSize
    ) throws IOException {
        if (mqEnabled) {
            SearchRpcRequest rpcRequest = SearchRpcRequest.builder()
                    .action("by_text")
                    .query(query)
                    .limit(limit)
                    .offset(offset)
                    .pageSize(pageSize)
                    .build();
            SearchRpcResponse rpcResponse = sendSearchRpc(rpcRequest);
            TextSearchResult result = new TextSearchResult();
            result.setResults(rpcResponse.getResults());
            result.setTotalElements(rpcResponse.getTotalElements());
            result.setOffset(rpcResponse.getOffset());
            return result;
        }

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("query", query);
        body.put("limit", limit);
        body.put("offset", offset);
        if (pageSize != null) body.put("pageSize", pageSize);
        TextSearchResult result = okHttpHelper.httpPost(
                buildUrl(searchConfig.getTextSearchPath()), null, body, TextSearchResult.class, null, null);
        if (result == null) throw new IOException("searchByText response is null");
        return result;
    }

    private SearchRpcResponse sendSearchRpc(SearchRpcRequest request) {
        try {
            Object rawResponse = rabbitTemplate.convertSendAndReceive(
                    RabbitMQConfig.AI_EXCHANGE,
                    RabbitMQConfig.SEARCH_REQUEST_ROUTING_KEY,
                    request
            );
            SearchRpcResponse response = coerceSearchRpcResponse(rawResponse);
            if (response == null) {
                throw new SearchException(
                        "AI_QUEUE_OVERLOAD",
                        "AI search queue timed out waiting for worker response",
                        HttpStatus.SERVICE_UNAVAILABLE
                );
            }
            if (response.getErrorCode() != null && !response.getErrorCode().isBlank()) {
                throw mapRpcError(response.getErrorCode(), response.getErrorMessage());
            }
            return response;
        } catch (SearchException e) {
            throw e;
        } catch (AmqpException e) {
            log.error("[SearchRPC] AMQP failure on action={}: {}", request.getAction(), e.getMessage());
            throw new SearchException(
                    "AI_QUEUE_OVERLOAD",
                    "AI search queue is overloaded or unavailable",
                    HttpStatus.SERVICE_UNAVAILABLE,
                    e
            );
        }
    }

    @SuppressWarnings("unchecked")
    private SearchRpcResponse coerceSearchRpcResponse(Object raw) {
        if (raw == null) {
            return null;
        }
        if (raw instanceof SearchRpcResponse typed) {
            return typed;
        }
        if (raw instanceof Map<?, ?> map) {
            List<RankedItem> items = new ArrayList<>();
            Object rawResults = map.get("results");
            if (rawResults instanceof List<?> list) {
                for (Object entry : list) {
                    if (entry instanceof RankedItem ri) {
                        items.add(ri);
                    } else if (entry instanceof Map<?, ?> itemMap) {
                        RankedItem ri = new RankedItem();
                        Object idObj = itemMap.get("imageId");
                        if (idObj instanceof Number n) {
                            ri.setImageId(n.longValue());
                        }
                        Object scoreObj = itemMap.get("score");
                        if (scoreObj instanceof Number n) {
                            ri.setScore(n.floatValue());
                        }
                        items.add(ri);
                    }
                }
            }
            return SearchRpcResponse.builder()
                    .results(items)
                    .totalElements(map.get("totalElements") instanceof Number n ? n.longValue() : null)
                    .offset(map.get("offset") instanceof Number n ? n.intValue() : null)
                    .queryAttributes((Map<String, List<String>>) map.get("queryAttributes"))
                    .targetAttributes((Map<String, List<String>>) map.get("targetAttributes"))
                    .textKeys((List<String>) map.get("textKeys"))
                    .composition(parseComposition(map.get("composition")))
                    .errorCode(map.get("errorCode") != null ? map.get("errorCode").toString() : null)
                    .errorMessage(map.get("errorMessage") != null ? map.get("errorMessage").toString() : null)
                    .build();
        }
        throw new IllegalStateException("Unexpected Search RPC reply type: " + raw.getClass().getName());
    }

    @SuppressWarnings("unchecked")
    private ComposedSearchDetails parseComposition(Object rawComposition) {
        if (rawComposition == null) {
            return null;
        }
        if (rawComposition instanceof ComposedSearchDetails typed) {
            return typed;
        }
        if (rawComposition instanceof Map<?, ?> compMap) {
            Map<String, List<String>> keep = (Map<String, List<String>>) compMap.get("keep");
            Map<String, List<String>> change = (Map<String, List<String>>) compMap.get("change");
            Map<String, List<String>> exclude = (Map<String, List<String>>) compMap.get("exclude");
            List<ComposedSearchDetails.MatchIssue> issues = new ArrayList<>();
            Object rawIssues = compMap.get("closestMatchIssues");
            if (rawIssues instanceof List<?> issueList) {
                for (Object item : issueList) {
                    if (item instanceof ComposedSearchDetails.MatchIssue mi) {
                        issues.add(mi);
                    } else if (item instanceof Map<?, ?> im) {
                        String attr = im.get("attribute") != null ? im.get("attribute").toString() : null;
                        String actual = im.get("actual") != null ? im.get("actual").toString() : null;
                        String reason = im.get("reason") != null ? im.get("reason").toString() : null;
                        issues.add(new ComposedSearchDetails.MatchIssue(attr, actual, reason));
                    }
                }
            }
            String matchMode = compMap.get("matchMode") instanceof String mode ? mode : null;
            boolean closestAvailable = Boolean.TRUE.equals(compMap.get("closestAvailable"));
            List<String> unverifiedClauses = compMap.get("unverifiedClauses") instanceof List<?> clauses
                    ? clauses.stream().filter(String.class::isInstance).map(String.class::cast).toList()
                    : List.of();
            List<Map<String, List<String>>> alternatives = compMap.get("alternatives") instanceof List<?> options
                    ? (List<Map<String, List<String>>>) options
                    : List.of();
            return new ComposedSearchDetails(
                    keep, change, exclude, issues, matchMode, closestAvailable, unverifiedClauses, alternatives
            );
        }
        return null;
    }

    private SearchException mapRpcError(String errorCode, String errorMessage) {
        String message = (errorMessage == null || errorMessage.isBlank()) ? "AI search failed" : errorMessage;
        HttpStatus status = switch (errorCode.toUpperCase()) {
            case "NOT_FOUND", "IMAGE_NOT_FOUND" -> HttpStatus.NOT_FOUND;
            case "BAD_REQUEST", "INVALID_INPUT" -> HttpStatus.BAD_REQUEST;
            case "AI_QUEUE_OVERLOAD", "SERVICE_UNAVAILABLE" -> HttpStatus.SERVICE_UNAVAILABLE;
            default -> HttpStatus.INTERNAL_SERVER_ERROR;
        };
        return new SearchException(errorCode, message, status);
    }

    @lombok.Data
    @lombok.Builder
    @lombok.NoArgsConstructor
    @lombok.AllArgsConstructor
    public static class SearchRpcRequest {
        private String action;
        private String storagePath;
        private List<Float> imageEmbedding;
        private String targetCategory;
        private Long imageId;
        private String query;
        private String modificationText;
        private Float imageWeight;
        private Boolean includeClosest;
        private Long excludedImageId;
        private Integer limit;
        private Integer offset;
        private Integer pageSize;
    }

    @lombok.Data
    @lombok.Builder
    @lombok.NoArgsConstructor
    @lombok.AllArgsConstructor
    public static class SearchRpcResponse {
        private List<RankedItem> results;
        private Long totalElements;
        private Integer offset;
        private Map<String, List<String>> queryAttributes;
        private Map<String, List<String>> targetAttributes;
        private List<String> textKeys;
        private ComposedSearchDetails composition;
        private String errorCode;
        private String errorMessage;
    }

    @lombok.Data
    public static class ComposedSearchResult {
        private List<RankedItem> results;
        private Long totalElements;
        private Integer offset;
        private Map<String, List<String>> targetAttributes;
        private List<String> textKeys;
        private ComposedSearchDetails composition;
    }

    @lombok.Data
    public static class RankedItem {
        private Long imageId;
        private Float score;
    }

    @lombok.Data
    public static class ImageSearchResult {
        private List<RankedItem> results;
        private Long totalElements;
        private Integer offset;
        private Map<String, List<String>> queryAttributes;
    }

    @lombok.Data
    public static class TextSearchResult {
        private List<RankedItem> results;
        private Long totalElements;
        private Integer offset;
    }

    private EmbeddingResponse getFullEmbeddingResponse(String url, EmbeddingRequest request, String mockSeed) throws IOException {
        if (mockEmbedding) {
            return EmbeddingResponse.builder()
                    .embedding(createMockEmbedding(mockSeed))
                    .build();
        }

        EmbeddingResponse response = okHttpHelper.httpPost(url, null, request, EmbeddingResponse.class, null, null);
        if (response == null || response.getEmbedding() == null || response.getEmbedding().isEmpty()) {
            throw new IOException("AI embedding response is empty");
        }
        return response;
    }

    private String buildUrl(String path) {
        return backendAiBaseUrl.replaceAll("/+$", "") + path;
    }

    private List<Float> createMockEmbedding(String seed) {
        Random random = new Random(Objects.hashCode(seed));
        List<Float> embedding = new ArrayList<>(qdrantProperties.getVectorSize());
        for (int i = 0; i < qdrantProperties.getVectorSize(); i++) {
            embedding.add((random.nextFloat() * 2) - 1);
        }
        return embedding;
    }
}

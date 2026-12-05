package com.imagesearch.backend_java.search.service;

import com.google.gson.Gson;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.imagesearch.backend_java.image.entity.ImageEntity;
import com.imagesearch.backend_java.search.config.QdrantProperties;
import com.imagesearch.backend_java.search.config.SearchConfig;
import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import okhttp3.HttpUrl;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

@Service
@RequiredArgsConstructor
@Slf4j
public class QdrantVectorService {
    private final OkHttpClient okHttpClient;
    private final Gson gson;
    private final QdrantProperties properties;
    private final SearchConfig searchConfig;

    /**
     * Chạy sau khi Spring Boot khởi động xong và tạo collection Qdrant nếu được cấu hình.
     */
    @EventListener(ApplicationReadyEvent.class)
    public void initializeCollectionOnStartup() {
        if (!properties.isInitializeOnStartup()) {
            return;
        }

        try {
            ensureImageCollection();
        } catch (IOException e) {
            log.warn("Could not initialize Qdrant collection '{}': {}", properties.getCollectionName(), e.getMessage());
        }
    }

    /**
     * Kiểm tra collection ảnh đã tồn tại trong Qdrant hay chưa.
     * Nếu Qdrant trả về 404 thì tạo collection mới với vector size và distance lấy từ config.
     */
    public void ensureImageCollection() throws IOException {
        String collectionUrl = collectionUrl();
        Request getRequest = new Request.Builder()
                .url(collectionUrl)
                .get()
                .build();

        try (Response response = okHttpClient.newCall(getRequest).execute()) {
            if (response.isSuccessful()) {
                return;
            }

            if (response.code() != 404) {
                throw new IOException("Qdrant collection check failed: HTTP " + response.code());
            }
        }

        Map<String, Object> vectorConfig = Map.of(
                "size", properties.getVectorSize(),
                "distance", properties.getDistance()
        );
        Map<String, Object> body = Map.of("vectors", vectorConfig);

        Request putRequest = new Request.Builder()
                .url(collectionUrl)
                .put(RequestBody.create(gson.toJson(body), searchConfig.getJsonMediaType()))
                .build();

        try (Response response = okHttpClient.newCall(putRequest).execute()) {
            if (!response.isSuccessful()) {
                throw new IOException("Qdrant collection creation failed: HTTP " + response.code());
            }
        }
    }

    /**
     * Lưu embedding của ảnh vào Qdrant, dùng image id làm point id.
     * ImageEntity phải được lưu vào database trước để có id.
     */
    public void upsertImageEmbedding(ImageEntity image) throws IOException {
        if (image.getId() == null) {
            throw new IllegalArgumentException("Image id is required for Qdrant point id");
        }
        if (image.getEmbedding() == null || image.getEmbedding().isEmpty()) {
            throw new IllegalArgumentException("Image embedding is required");
        }

        upsertImageEmbedding(image.getId(), image.getEmbedding());
    }

    /**
     * Upsert một vector point vào Qdrant.
     * Project không lưu payload trong Qdrant, metadata ảnh sẽ được lấy từ PostgreSQL theo id.
     */
    public void upsertImageEmbedding(Long imageId, List<Float> embedding) throws IOException {
        validateEmbedding(embedding);

        QdrantPoint point = QdrantPoint.builder()
                .id(imageId)
                .vector(embedding)
                .build();

        Map<String, Object> body = Map.of("points", List.of(point));

        HttpUrl url = HttpUrl.parse(collectionUrl() + "/points")
                .newBuilder()
                .addQueryParameter("wait", "true")
                .build();

        Request request = new Request.Builder()
                .url(url)
                .put(RequestBody.create(gson.toJson(body), searchConfig.getJsonMediaType()))
                .build();

        try (Response response = okHttpClient.newCall(request).execute()) {
            if (!response.isSuccessful()) {
                throw new IOException("Qdrant point upsert failed: HTTP " + response.code());
            }
        }
    }

    /**
     * Tìm kiếm ảnh tương đồng trong Qdrant bằng vector embedding.
     * Response chỉ cần point id và score, payload đang được tắt.
     */
    public JsonObject searchByEmbedding(List<Float> embedding, int limit) throws IOException {
        return searchByEmbedding(embedding, limit, 0, null);
    }

    /**
     * Tìm kiếm ảnh tương đồng, có thể kèm theo bộ lọc cứng (payload filter) nhắm vào
     * các trường metadata_ai (vd. category, color) đã được bóc tách từ câu tìm kiếm.
     */
    public JsonObject searchByEmbedding(List<Float> embedding, int limit, Map<String, List<String>> filters) throws IOException {
        return searchByEmbedding(embedding, limit, 0, filters);
    }

    /**
     * Tìm kiếm ảnh tương đồng trong Qdrant có phân trang phía Vector DB (offset + limit)
     * và tùy chọn bộ lọc cứng payload.
     */
    public JsonObject searchByEmbedding(
            List<Float> embedding,
            int limit,
            int offset,
            Map<String, List<String>> filters
    ) throws IOException {
        validateEmbedding(embedding);
        validatePagination(limit, offset);

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("vector", embedding);
        body.put("limit", limit);
        body.put("offset", offset);

        JsonObject filterJson = buildPayloadFilter(filters);
        if (filterJson != null) {
            body.put("filter", filterJson);
        }

        Request request = new Request.Builder()
                .url(collectionUrl() + "/points/search")
                .post(RequestBody.create(gson.toJson(body), searchConfig.getJsonMediaType()))
                .build();

        try (Response response = okHttpClient.newCall(request).execute()) {
            String raw = response.body() == null ? "" : response.body().string();
            if (!response.isSuccessful()) {
                throw new IOException("Qdrant vector search failed: HTTP " + response.code() + " " + raw);
            }
            return gson.fromJson(raw, JsonObject.class);
        }
    }

    /**
     * Build Qdrant "must" filter khớp chính xác payload metadata_ai.<attr>, dựa theo
     * filter mà AI service bóc tách từ câu tìm kiếm. YÊU CẦU: point phải có payload
     * "metadata_ai" được set lúc upsert, nếu không filter này luôn trả về rỗng.
     */
    private JsonObject buildPayloadFilter(Map<String, List<String>> filters) {
        if (filters == null || filters.isEmpty()) {
            return null;
        }

        JsonArray must = new JsonArray();
        for (Map.Entry<String, List<String>> entry : filters.entrySet()) {
            List<String> values = entry.getValue();
            if (values == null || values.isEmpty()) {
                continue;
            }

            JsonObject condition = new JsonObject();
            condition.addProperty("key", "metadata_ai." + entry.getKey());

            JsonObject match = new JsonObject();
            if (values.size() == 1) {
                // Chỉ 1 giá trị: khớp tuyệt đối (MatchValue)
                match.addProperty("value", values.get(0));
            } else {
                // Nhiều giá trị (vd. gom nhóm "quần" -> Quần âu/Quần jean/Quần short):
                // khớp 1 trong danh sách (MatchAny)
                JsonArray any = new JsonArray();
                values.forEach(any::add);
                match.add("any", any);
            }
            condition.add("match", match);
            must.add(condition);
        }

        if (must.isEmpty()) {
            return null;
        }

        JsonObject filterJson = new JsonObject();
        filterJson.add("must", must);
        return filterJson;
    }

    /**
     * Uses an existing Qdrant point as the nearest-neighbour query, so no embedding service is needed.
     */
    public JsonObject searchByPointId(Long imageId, int limit) throws IOException {
        return searchByPointId(imageId, limit, 0);
    }

    /**
     * Uses an existing Qdrant point as the nearest-neighbour query with native Qdrant offset/limit pagination.
     */
    public JsonObject searchByPointId(Long imageId, int limit, int offset) throws IOException {
        if (imageId == null) {
            throw new IllegalArgumentException("Image id is required");
        }
        validatePagination(limit, offset);

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("query", imageId);
        body.put("limit", limit);
        body.put("offset", offset);
        body.put("with_payload", false);
        body.put("with_vector", false);

        Request request = new Request.Builder()
                .url(collectionUrl() + "/points/query")
                .post(RequestBody.create(gson.toJson(body), searchConfig.getJsonMediaType()))
                .build();

        try (Response response = okHttpClient.newCall(request).execute()) {
            String raw = response.body() == null ? "" : response.body().string();
            if (!response.isSuccessful()) {
                throw new IOException("Qdrant point search failed: HTTP " + response.code() + " " + raw);
            }
            return gson.fromJson(raw, JsonObject.class);
        }
    }

    /**
     * Đếm chính xác số lượng point trong Qdrant khớp với filter (nếu có).
     */
    public long countPoints(Map<String, List<String>> filters) throws IOException {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("exact", true);

        JsonObject filterJson = buildPayloadFilter(filters);
        if (filterJson != null) {
            body.put("filter", filterJson);
        }

        Request request = new Request.Builder()
                .url(collectionUrl() + "/points/count")
                .post(RequestBody.create(gson.toJson(body), searchConfig.getJsonMediaType()))
                .build();

        try (Response response = okHttpClient.newCall(request).execute()) {
            String raw = response.body() == null ? "" : response.body().string();
            if (!response.isSuccessful()) {
                throw new IOException("Qdrant point count failed: HTTP " + response.code() + " " + raw);
            }
            JsonObject json = gson.fromJson(raw, JsonObject.class);
            if (json == null || !json.has("result") || json.get("result").isJsonNull()) {
                return 0L;
            }
            JsonObject result = json.getAsJsonObject("result");
            return result.has("count") && !result.get("count").isJsonNull()
                    ? result.get("count").getAsLong()
                    : 0L;
        }
    }

    /**
     * Duyệt tuần tự collection Qdrant theo từng trang kích thước cố định (cursor-based scroll)
     * mà không tải toàn bộ collection vào bộ nhớ.
     */
    public QdrantScrollResult scrollPoints(int limit, String nextPageOffset, boolean withPayload) throws IOException {
        if (limit <= 0) {
            throw new IllegalArgumentException("Limit must be greater than 0");
        }

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("limit", limit);
        body.put("with_payload", withPayload);
        body.put("with_vector", false);
        if (nextPageOffset != null && !nextPageOffset.isBlank()) {
            body.put("offset", parseScrollOffset(nextPageOffset));
        }

        Request request = new Request.Builder()
                .url(collectionUrl() + "/points/scroll")
                .post(RequestBody.create(gson.toJson(body), searchConfig.getJsonMediaType()))
                .build();

        try (Response response = okHttpClient.newCall(request).execute()) {
            String raw = response.body() == null ? "" : response.body().string();
            if (!response.isSuccessful()) {
                throw new IOException("Qdrant point scroll failed: HTTP " + response.code() + " " + raw);
            }
            JsonObject json = gson.fromJson(raw, JsonObject.class);
            if (json == null || !json.has("result") || json.get("result").isJsonNull()) {
                return new QdrantScrollResult(List.of(), null);
            }
            JsonObject result = json.getAsJsonObject("result");
            List<QdrantScrollPoint> points = new ArrayList<>();
            if (result.has("points") && result.get("points").isJsonArray()) {
                JsonArray array = result.getAsJsonArray("points");
                for (int i = 0; i < array.size(); i++) {
                    JsonObject item = array.get(i).getAsJsonObject();
                    Long id = parsePointId(item);
                    JsonObject payload = item.has("payload") && item.get("payload").isJsonObject()
                            ? item.getAsJsonObject("payload")
                            : null;
                    points.add(new QdrantScrollPoint(id, payload));
                }
            }
            String nextOffset = null;
            if (result.has("next_page_offset") && !result.get("next_page_offset").isJsonNull()) {
                nextOffset = result.get("next_page_offset").getAsString();
            }
            return new QdrantScrollResult(points, nextOffset);
        }
    }

    /**
     * Lấy vector embedding của 1 point từ Qdrant theo image id.
     */
    public List<Float> getEmbeddingByPointId(Long imageId) throws IOException {
        if (imageId == null) {
            throw new IllegalArgumentException("Image id is required");
        }

        Request request = new Request.Builder()
                .url(collectionUrl() + "/points/" + imageId)
                .get()
                .build();

        try (Response response = okHttpClient.newCall(request).execute()) {
            String raw = response.body() == null ? "" : response.body().string();
            if (!response.isSuccessful()) {
                log.warn("Qdrant point {} not found or error: HTTP {} {}", imageId, response.code(), raw);
                return null;
            }
            JsonObject json = gson.fromJson(raw, JsonObject.class);
            if (json == null || !json.has("result") || json.get("result").isJsonNull()) {
                return null;
            }
            JsonObject result = json.getAsJsonObject("result");
            if (!result.has("vector") || !result.get("vector").isJsonArray()) {
                return null;
            }
            JsonArray vecArray = result.getAsJsonArray("vector");
            List<Float> embedding = new java.util.ArrayList<>(vecArray.size());
            for (int i = 0; i < vecArray.size(); i++) {
                embedding.add(vecArray.get(i).getAsFloat());
            }
            return embedding;
        }
    }

    /**
     * Xoa point embedding cua anh trong Qdrant theo image id.
     */
    public void deleteImageEmbedding(Long imageId) throws IOException {
        if (imageId == null) {
            throw new IllegalArgumentException("Image id is required");
        }

        Map<String, Object> body = Map.of("points", List.of(imageId));

        HttpUrl url = HttpUrl.parse(collectionUrl() + "/points/delete")
                .newBuilder()
                .addQueryParameter("wait", "true")
                .build();

        Request request = new Request.Builder()
                .url(url)
                .post(RequestBody.create(gson.toJson(body), searchConfig.getJsonMediaType()))
                .build();

        try (Response response = okHttpClient.newCall(request).execute()) {
            if (!response.isSuccessful()) {
                throw new IOException("Qdrant point delete failed: HTTP " + response.code());
            }
        }
    }

    /**
     * Kiểm tra embedding hợp lệ và đúng số chiều trước khi gọi HTTP sang Qdrant.
     */
    private void validateEmbedding(List<Float> embedding) {
        if (embedding == null || embedding.isEmpty()) {
            throw new IllegalArgumentException("Embedding is required");
        }
        if (embedding.size() != properties.getVectorSize()) {
            throw new IllegalArgumentException("Embedding size must be " + properties.getVectorSize());
        }
    }

    private void validatePagination(int limit, int offset) {
        if (limit <= 0) {
            throw new IllegalArgumentException("Limit must be greater than 0");
        }
        if (offset < 0) {
            throw new IllegalArgumentException("Offset must be greater than or equal to 0");
        }
    }

    private Object parseScrollOffset(String nextPageOffset) {
        if (nextPageOffset.matches("\\d+")) {
            try {
                return Long.parseLong(nextPageOffset);
            } catch (NumberFormatException ignored) {
                return nextPageOffset;
            }
        }
        return nextPageOffset;
    }

    private Long parsePointId(JsonObject item) {
        if (item == null || !item.has("id") || item.get("id").isJsonNull()) {
            return null;
        }
        if (item.get("id").getAsJsonPrimitive().isNumber()) {
            return item.get("id").getAsLong();
        }
        try {
            return Long.parseLong(item.get("id").getAsString());
        } catch (NumberFormatException ignored) {
            return null;
        }
    }

    /**
     * Tạo URL gốc tới collection Qdrant đang được cấu hình.
     */
    private String collectionUrl() {
        return properties.getUrl() + "/collections/" + properties.getCollectionName();
    }

    public record QdrantScrollPoint(Long id, JsonObject payload) {
    }

    public record QdrantScrollResult(List<QdrantScrollPoint> points, String nextPageOffset) {
    }

    /**
     * Item trong request body khi upsert point vào Qdrant.
     */
    @Getter
    @Builder
    @NoArgsConstructor
    @AllArgsConstructor
    private static class QdrantPoint {
        private Long id;
        private List<Float> vector;
    }
}

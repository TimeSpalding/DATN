package com.imagesearch.backend_java.search;

import com.google.gson.Gson;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.imagesearch.backend_java.search.config.QdrantProperties;
import com.imagesearch.backend_java.search.config.SearchConfig;
import com.imagesearch.backend_java.search.service.QdrantVectorService;
import com.sun.net.httpserver.HttpServer;
import okhttp3.OkHttpClient;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class QdrantVectorServicePaginationTest {

    private HttpServer server;
    private QdrantVectorService service;
    private AtomicReference<String> lastMethod;
    private AtomicReference<String> lastPath;
    private AtomicReference<String> lastRequestBody;
    private AtomicReference<String> responseBody;

    @BeforeEach
    void setUp() throws IOException {
        lastMethod = new AtomicReference<>();
        lastPath = new AtomicReference<>();
        lastRequestBody = new AtomicReference<>();
        responseBody = new AtomicReference<>("{\"result\":[]}");

        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            lastMethod.set(exchange.getRequestMethod());
            lastPath.set(exchange.getRequestURI().getPath());
            byte[] reqBytes = exchange.getRequestBody().readAllBytes();
            lastRequestBody.set(new String(reqBytes, StandardCharsets.UTF_8));

            byte[] respBytes = responseBody.get().getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, respBytes.length);
            try (OutputStream os = exchange.getResponseBody()) {
                os.write(respBytes);
            }
        });
        server.start();

        QdrantProperties properties = new QdrantProperties();
        properties.setUrl("http://127.0.0.1:" + server.getAddress().getPort());
        properties.setCollectionName("images");
        properties.setVectorSize(4);
        properties.setInitializeOnStartup(false);

        SearchConfig searchConfig = new SearchConfig();
        service = new QdrantVectorService(new OkHttpClient(), new Gson(), properties, searchConfig);
    }

    @AfterEach
    void tearDown() {
        if (server != null) {
            server.stop(0);
        }
    }

    @Test
    @DisplayName("searchByEmbedding sends offset, limit, vector, and filter to /points/search")
    void searchByEmbeddingSendsOffsetAndLimit() throws IOException {
        responseBody.set("{\"result\":[{\"id\":101,\"score\":0.91},{\"id\":102,\"score\":0.89}]}");

        JsonObject result = service.searchByEmbedding(
                List.of(0.1f, 0.2f, 0.3f, 0.4f),
                20,
                40,
                Map.of("category", List.of("áo sơ mi"))
        );

        assertThat(lastMethod.get()).isEqualTo("POST");
        assertThat(lastPath.get()).isEqualTo("/collections/images/points/search");

        JsonObject sent = JsonParser.parseString(lastRequestBody.get()).getAsJsonObject();
        assertThat(sent.get("limit").getAsInt()).isEqualTo(20);
        assertThat(sent.get("offset").getAsInt()).isEqualTo(40);
        assertThat(sent.getAsJsonArray("vector")).hasSize(4);
        assertThat(sent.has("filter")).isTrue();
        assertThat(result.getAsJsonArray("result")).hasSize(2);
    }

    @Test
    @DisplayName("searchByPointId sends offset and limit in JSON body to /points/query")
    void searchByPointIdSendsOffsetAndLimit() throws IOException {
        responseBody.set("{\"result\":{\"points\":[{\"id\":205,\"score\":0.88}]}}");

        JsonObject result = service.searchByPointId(55L, 15, 30);

        assertThat(lastMethod.get()).isEqualTo("POST");
        assertThat(lastPath.get()).isEqualTo("/collections/images/points/query");

        JsonObject sent = JsonParser.parseString(lastRequestBody.get()).getAsJsonObject();
        assertThat(sent.get("query").getAsLong()).isEqualTo(55L);
        assertThat(sent.get("limit").getAsInt()).isEqualTo(15);
        assertThat(sent.get("offset").getAsInt()).isEqualTo(30);
        assertThat(sent.get("with_payload").getAsBoolean()).isFalse();
        assertThat(sent.get("with_vector").getAsBoolean()).isFalse();
        assertThat(result.getAsJsonObject("result").getAsJsonArray("points")).hasSize(1);
    }

    @Test
    @DisplayName("scrollPoints sends limit, cursor offset, and parses points + next_page_offset")
    void scrollPointsSendsCursorAndParsesNextPageOffset() throws IOException {
        responseBody.set("""
                {
                  "result": {
                    "points": [
                      {"id": 11, "payload": {"category": "áo thun"}},
                      {"id": 12, "payload": {"category": "quần jean"}}
                    ],
                    "next_page_offset": 12
                  }
                }
                """);

        QdrantVectorService.QdrantScrollResult page = service.scrollPoints(2, "10", true);

        assertThat(lastMethod.get()).isEqualTo("POST");
        assertThat(lastPath.get()).isEqualTo("/collections/images/points/scroll");

        JsonObject sent = JsonParser.parseString(lastRequestBody.get()).getAsJsonObject();
        assertThat(sent.get("limit").getAsInt()).isEqualTo(2);
        assertThat(sent.get("offset").getAsLong()).isEqualTo(10L);
        assertThat(sent.get("with_payload").getAsBoolean()).isTrue();
        assertThat(sent.get("with_vector").getAsBoolean()).isFalse();

        assertThat(page.points()).hasSize(2);
        assertThat(page.points().get(0).id()).isEqualTo(11L);
        assertThat(page.points().get(0).payload().get("category").getAsString()).isEqualTo("áo thun");
        assertThat(page.nextPageOffset()).isEqualTo("12");
    }

    @Test
    @DisplayName("countPoints sends exact=true and filter to /points/count")
    void countPointsSendsExactAndFilter() throws IOException {
        responseBody.set("{\"result\":{\"count\":1425}}");

        long count = service.countPoints(Map.of("color", List.of("đen", "trắng")));

        assertThat(lastMethod.get()).isEqualTo("POST");
        assertThat(lastPath.get()).isEqualTo("/collections/images/points/count");

        JsonObject sent = JsonParser.parseString(lastRequestBody.get()).getAsJsonObject();
        assertThat(sent.get("exact").getAsBoolean()).isTrue();
        assertThat(sent.has("filter")).isTrue();
        assertThat(count).isEqualTo(1425L);
    }

    @Test
    @DisplayName("Negative offset or non-positive limit is rejected cleanly")
    void rejectsInvalidPaginationBounds() {
        assertThatThrownBy(() -> service.searchByEmbedding(List.of(0.1f, 0.2f, 0.3f, 0.4f), 10, -1, null))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> service.searchByPointId(1L, 0, 0))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> service.scrollPoints(0, null, false))
                .isInstanceOf(IllegalArgumentException.class);
    }
}

package com.imagesearch.backend_java.mq;

import com.imagesearch.backend_java.config.RabbitMQConfig;
import com.imagesearch.backend_java.search.config.QdrantProperties;
import com.imagesearch.backend_java.search.config.SearchConfig;
import com.imagesearch.backend_java.search.dto.request.ComposedEmbeddingRequest;
import com.imagesearch.backend_java.search.exception.SearchException;
import com.imagesearch.backend_java.search.network.OkHttpHelper;
import com.imagesearch.backend_java.search.service.AiEmbeddingClient;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.amqp.AmqpException;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.http.HttpStatus;
import org.springframework.test.util.ReflectionTestUtils;

import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.*;

@ExtendWith(MockitoExtension.class)
class SearchMqGatewayTest {

    @Mock
    private OkHttpHelper okHttpHelper;

    @Mock
    private RabbitTemplate rabbitTemplate;

    private SearchConfig searchConfig;
    private QdrantProperties qdrantProperties;
    private AiEmbeddingClient aiEmbeddingClient;

    @BeforeEach
    void setUp() {
        searchConfig = new SearchConfig();
        qdrantProperties = new QdrantProperties();
        aiEmbeddingClient = new AiEmbeddingClient(okHttpHelper, qdrantProperties, searchConfig, rabbitTemplate);
        ReflectionTestUtils.setField(aiEmbeddingClient, "backendAiBaseUrl", "http://localhost:8000");
        ReflectionTestUtils.setField(aiEmbeddingClient, "mockEmbedding", false);
        ReflectionTestUtils.setField(aiEmbeddingClient, "mqEnabled", true);
    }

    @Test
    @DisplayName("searchByText sends AMQP RPC request with pagination params and deserializes SearchRpcResponse")
    void searchByTextUsesRabbitRpcAndReturnsPaginatedItems() throws Exception {
        AiEmbeddingClient.RankedItem item1 = new AiEmbeddingClient.RankedItem();
        item1.setImageId(11L);
        item1.setScore(0.91f);
        AiEmbeddingClient.RankedItem item2 = new AiEmbeddingClient.RankedItem();
        item2.setImageId(22L);
        item2.setScore(0.84f);

        AiEmbeddingClient.SearchRpcResponse rpcReply = AiEmbeddingClient.SearchRpcResponse.builder()
                .results(List.of(item1, item2))
                .totalElements(47L)
                .offset(20)
                .build();

        when(rabbitTemplate.convertSendAndReceive(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.SEARCH_REQUEST_ROUTING_KEY),
                any(AiEmbeddingClient.SearchRpcRequest.class)
        )).thenReturn(rpcReply);

        AiEmbeddingClient.TextSearchResult result = aiEmbeddingClient.searchByText("ao so mi trang", 100, 20, 20);

        ArgumentCaptor<AiEmbeddingClient.SearchRpcRequest> reqCaptor =
                ArgumentCaptor.forClass(AiEmbeddingClient.SearchRpcRequest.class);
        verify(rabbitTemplate).convertSendAndReceive(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.SEARCH_REQUEST_ROUTING_KEY),
                reqCaptor.capture()
        );
        verifyNoInteractions(okHttpHelper);

        AiEmbeddingClient.SearchRpcRequest sent = reqCaptor.getValue();
        assertThat(sent.getAction()).isEqualTo("by_text");
        assertThat(sent.getQuery()).isEqualTo("ao so mi trang");
        assertThat(sent.getLimit()).isEqualTo(100);
        assertThat(sent.getOffset()).isEqualTo(20);
        assertThat(sent.getPageSize()).isEqualTo(20);

        assertThat(result.getTotalElements()).isEqualTo(47L);
        assertThat(result.getOffset()).isEqualTo(20);
        assertThat(result.getResults()).hasSize(2);
        assertThat(result.getResults().get(0).getImageId()).isEqualTo(11L);
        assertThat(result.getResults().get(1).getImageId()).isEqualTo(22L);
    }

    @Test
    @DisplayName("searchByImage, searchByImageId, and getComposedSearchResults coerce Map RPC replies accurately")
    void imageAndComposedSearchDeserializeMapRpcReplies() throws Exception {
        Map<String, Object> mapReply = Map.of(
                "results", List.of(Map.of("imageId", 501, "score", 0.88)),
                "totalElements", 15,
                "offset", 5,
                "queryAttributes", Map.of("category", List.of("shirt")),
                "targetAttributes", Map.of("color", List.of("black")),
                "textKeys", List.of("color")
        );

        when(rabbitTemplate.convertSendAndReceive(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.SEARCH_REQUEST_ROUTING_KEY),
                any(AiEmbeddingClient.SearchRpcRequest.class)
        )).thenReturn(mapReply);

        ArgumentCaptor<AiEmbeddingClient.SearchRpcRequest> reqCaptor =
                ArgumentCaptor.forClass(AiEmbeddingClient.SearchRpcRequest.class);

        AiEmbeddingClient.ImageSearchResult byImage =
                aiEmbeddingClient.searchByImage("search/query.jpg", null, 50, 5, 10);
        assertThat(byImage.getTotalElements()).isEqualTo(15L);
        assertThat(byImage.getOffset()).isEqualTo(5);
        assertThat(byImage.getQueryAttributes()).containsEntry("category", List.of("shirt"));
        assertThat(byImage.getResults().get(0).getImageId()).isEqualTo(501L);

        AiEmbeddingClient.ImageSearchResult byId =
                aiEmbeddingClient.searchByImageId(99L, 50, 5, 10);
        assertThat(byId.getResults().get(0).getImageId()).isEqualTo(501L);

        ComposedEmbeddingRequest composedReq = ComposedEmbeddingRequest.builder()
                .storagePath("catalog/item.jpg")
                .modificationText("mau den")
                .imageWeight(0.6f)
                .build();
        AiEmbeddingClient.ComposedSearchResult composed =
                aiEmbeddingClient.getComposedSearchResults(composedReq, 50, 5, 10, 99L);
        assertThat(composed.getTotalElements()).isEqualTo(15L);
        assertThat(composed.getOffset()).isEqualTo(5);
        assertThat(composed.getTargetAttributes()).containsEntry("color", List.of("black"));
        assertThat(composed.getTextKeys()).containsExactly("color");

        verify(rabbitTemplate, times(3)).convertSendAndReceive(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.SEARCH_REQUEST_ROUTING_KEY),
                reqCaptor.capture()
        );
        List<AiEmbeddingClient.SearchRpcRequest> captured = reqCaptor.getAllValues();
        assertThat(captured.get(0).getAction()).isEqualTo("by_image");
        assertThat(captured.get(0).getStoragePath()).isEqualTo("search/query.jpg");
        assertThat(captured.get(0).getOffset()).isEqualTo(5);
        assertThat(captured.get(0).getPageSize()).isEqualTo(10);
        assertThat(captured.get(0).getLimit()).isEqualTo(50);

        assertThat(captured.get(1).getAction()).isEqualTo("by_image_id");
        assertThat(captured.get(1).getImageId()).isEqualTo(99L);

        assertThat(captured.get(2).getAction()).isEqualTo("composed");
        assertThat(captured.get(2).getStoragePath()).isEqualTo("catalog/item.jpg");
        assertThat(captured.get(2).getModificationText()).isEqualTo("mau den");
        assertThat(captured.get(2).getImageWeight()).isEqualTo(0.6f);
        assertThat(captured.get(2).getExcludedImageId()).isEqualTo(99L);
        assertThat(captured.get(2).getOffset()).isEqualTo(5);
        assertThat(captured.get(2).getPageSize()).isEqualTo(10);
    }

    @Test
    @DisplayName("Null reply timeout and AmqpException map to 503 SERVICE_UNAVAILABLE (AI_QUEUE_OVERLOAD)")
    void timeoutAndQueueOverflowMapTo503ServiceUnavailable() {
        when(rabbitTemplate.convertSendAndReceive(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.SEARCH_REQUEST_ROUTING_KEY),
                any(Object.class)
        )).thenReturn(null);

        assertThatThrownBy(() -> aiEmbeddingClient.searchByText("jacket", 20, 0, 20))
                .isInstanceOf(SearchException.class)
                .satisfies(ex -> {
                    SearchException se = (SearchException) ex;
                    assertThat(se.getCode()).isEqualTo("AI_QUEUE_OVERLOAD");
                    assertThat(se.getStatus()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
                });

        when(rabbitTemplate.convertSendAndReceive(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.SEARCH_REQUEST_ROUTING_KEY),
                any(Object.class)
        )).thenThrow(new AmqpException("queue max-length overflow reject-publish"));

        assertThatThrownBy(() -> aiEmbeddingClient.searchByImageId(7L, 20, 0, 20))
                .isInstanceOf(SearchException.class)
                .satisfies(ex -> {
                    SearchException se = (SearchException) ex;
                    assertThat(se.getCode()).isEqualTo("AI_QUEUE_OVERLOAD");
                    assertThat(se.getStatus()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
                });
    }

    @Test
    @DisplayName("RPC errorCode maps cleanly to HTTP status codes (404/400/503)")
    void rpcErrorCodeMapsToExpectedHttpStatus() {
        when(rabbitTemplate.convertSendAndReceive(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.SEARCH_REQUEST_ROUTING_KEY),
                any(Object.class)
        )).thenReturn(AiEmbeddingClient.SearchRpcResponse.builder()
                .errorCode("IMAGE_NOT_FOUND")
                .errorMessage("Image 404 not found in Qdrant")
                .build());

        assertThatThrownBy(() -> aiEmbeddingClient.searchByImageId(404L, 20, 0, 20))
                .isInstanceOf(SearchException.class)
                .satisfies(ex -> {
                    SearchException se = (SearchException) ex;
                    assertThat(se.getCode()).isEqualTo("IMAGE_NOT_FOUND");
                    assertThat(se.getStatus()).isEqualTo(HttpStatus.NOT_FOUND);
                });

        when(rabbitTemplate.convertSendAndReceive(
                eq(RabbitMQConfig.AI_EXCHANGE),
                eq(RabbitMQConfig.SEARCH_REQUEST_ROUTING_KEY),
                any(Object.class)
        )).thenReturn(AiEmbeddingClient.SearchRpcResponse.builder()
                .errorCode("BAD_REQUEST")
                .errorMessage("query is required")
                .build());

        assertThatThrownBy(() -> aiEmbeddingClient.searchByText("", 20, 0, 20))
                .isInstanceOf(SearchException.class)
                .satisfies(ex -> {
                    SearchException se = (SearchException) ex;
                    assertThat(se.getCode()).isEqualTo("BAD_REQUEST");
                    assertThat(se.getStatus()).isEqualTo(HttpStatus.BAD_REQUEST);
                });
    }

    @Test
    @DisplayName("RabbitMQConfig configures search queue backpressure (max-length=200, reject-publish, ttl=15000ms)")
    void searchQueueBackpressureConfigurationMatchesContract() {
        RabbitMQConfig config = new RabbitMQConfig();
        org.springframework.amqp.core.Queue searchQueue = config.searchRequestQueue();
        assertThat(searchQueue.getName()).isEqualTo(RabbitMQConfig.SEARCH_REQUEST_QUEUE);
        assertThat(searchQueue.isDurable()).isFalse();
        assertThat(searchQueue.getArguments())
                .containsEntry("x-max-length", 200L)
                .containsEntry("x-overflow", "reject-publish")
                .containsEntry("x-message-ttl", 15000);
    }

    @Test
    @DisplayName("When integration.mq.enabled=false, falls back to OkHttpHelper HTTP POST without touching RabbitTemplate")
    void disabledMqFlagFallsBackToHttp() throws Exception {
        ReflectionTestUtils.setField(aiEmbeddingClient, "mqEnabled", false);
        AiEmbeddingClient.TextSearchResult httpReply = new AiEmbeddingClient.TextSearchResult();
        httpReply.setTotalElements(1L);
        httpReply.setOffset(0);
        when(okHttpHelper.httpPost(anyString(), isNull(), any(), eq(AiEmbeddingClient.TextSearchResult.class), isNull(), isNull()))
                .thenReturn(httpReply);

        AiEmbeddingClient.TextSearchResult res = aiEmbeddingClient.searchByText("dress", 50, 10, 10);

        assertThat(res).isSameAs(httpReply);
        verifyNoInteractions(rabbitTemplate);
        verify(okHttpHelper).httpPost(
                eq("http://localhost:8000/api/v1/search/by-text"),
                isNull(),
                argThat(body -> {
                    @SuppressWarnings("unchecked")
                    Map<String, Object> m = (Map<String, Object>) body;
                    return "dress".equals(m.get("query"))
                            && Integer.valueOf(50).equals(m.get("limit"))
                            && Integer.valueOf(10).equals(m.get("offset"))
                            && Integer.valueOf(10).equals(m.get("pageSize"));
                }),
                eq(AiEmbeddingClient.TextSearchResult.class),
                isNull(),
                isNull()
        );
    }
}

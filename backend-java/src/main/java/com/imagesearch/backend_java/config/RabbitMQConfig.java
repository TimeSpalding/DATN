package com.imagesearch.backend_java.config;

import org.springframework.amqp.core.Binding;
import org.springframework.amqp.core.BindingBuilder;
import org.springframework.amqp.core.DirectExchange;
import org.springframework.amqp.core.Queue;
import org.springframework.amqp.core.QueueBuilder;
import org.springframework.amqp.rabbit.connection.ConnectionFactory;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.amqp.support.converter.JacksonJsonMessageConverter;
import org.springframework.amqp.support.converter.MessageConverter;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class RabbitMQConfig {

    public static final String AI_EXCHANGE = "ai.direct";
    public static final String AI_DLX_EXCHANGE = "ai.dlx";

    public static final String TRYON_REQUEST_QUEUE = "ai.tryon.requests";
    public static final String TRYON_RESULT_QUEUE = "ai.tryon.results";
    public static final String TRYON_DLQ = "ai.tryon.dlq";
    public static final String TRYON_REQUEST_ROUTING_KEY = "ai.tryon.request";
    public static final String TRYON_RESULT_ROUTING_KEY = "ai.tryon.result";
    public static final String TRYON_DLQ_ROUTING_KEY = "ai.tryon.dlq";

    public static final String SEARCH_REQUEST_QUEUE = "ai.search.requests";
    public static final String SEARCH_REQUEST_ROUTING_KEY = "ai.search.request";

    public static final String INDEXING_REQUEST_QUEUE = "ai.indexing.requests";
    public static final String INDEXING_DLQ = "ai.indexing.dlq";
    public static final String INDEXING_REQUEST_ROUTING_KEY = "ai.indexing.request";
    public static final String INDEXING_DLQ_ROUTING_KEY = "ai.indexing.dlq";

    @Value("${integration.mq.search-reply-timeout-ms:12000}")
    private long searchReplyTimeoutMs;

    @Bean
    public DirectExchange aiDirectExchange() {
        return new DirectExchange(AI_EXCHANGE, true, false);
    }

    @Bean
    public DirectExchange aiDeadLetterExchange() {
        return new DirectExchange(AI_DLX_EXCHANGE, true, false);
    }

    @Bean
    public Queue tryonRequestQueue() {
        return QueueBuilder.durable(TRYON_REQUEST_QUEUE)
                .deadLetterExchange(AI_DLX_EXCHANGE)
                .deadLetterRoutingKey(TRYON_DLQ_ROUTING_KEY)
                .build();
    }

    @Bean
    public Queue tryonResultQueue() {
        return QueueBuilder.durable(TRYON_RESULT_QUEUE)
                .deadLetterExchange(AI_DLX_EXCHANGE)
                .deadLetterRoutingKey(TRYON_DLQ_ROUTING_KEY)
                .build();
    }

    @Bean
    public Queue tryonDlq() {
        return QueueBuilder.durable(TRYON_DLQ).build();
    }

    @Bean
    public Queue searchRequestQueue() {
        return QueueBuilder.nonDurable(SEARCH_REQUEST_QUEUE)
                .maxLength(200)
                .overflow(QueueBuilder.Overflow.rejectPublish)
                .ttl(15000)
                .build();
    }

    @Bean
    public Queue indexingRequestQueue() {
        return QueueBuilder.durable(INDEXING_REQUEST_QUEUE)
                .deadLetterExchange(AI_DLX_EXCHANGE)
                .deadLetterRoutingKey(INDEXING_DLQ_ROUTING_KEY)
                .build();
    }

    @Bean
    public Queue indexingDlq() {
        return QueueBuilder.durable(INDEXING_DLQ).build();
    }

    @Bean
    public Binding tryonRequestBinding(Queue tryonRequestQueue, DirectExchange aiDirectExchange) {
        return BindingBuilder.bind(tryonRequestQueue).to(aiDirectExchange).with(TRYON_REQUEST_ROUTING_KEY);
    }

    @Bean
    public Binding tryonResultBinding(Queue tryonResultQueue, DirectExchange aiDirectExchange) {
        return BindingBuilder.bind(tryonResultQueue).to(aiDirectExchange).with(TRYON_RESULT_ROUTING_KEY);
    }

    @Bean
    public Binding tryonDlqBinding(Queue tryonDlq, DirectExchange aiDeadLetterExchange) {
        return BindingBuilder.bind(tryonDlq).to(aiDeadLetterExchange).with(TRYON_DLQ_ROUTING_KEY);
    }

    @Bean
    public Binding searchRequestBinding(Queue searchRequestQueue, DirectExchange aiDirectExchange) {
        return BindingBuilder.bind(searchRequestQueue).to(aiDirectExchange).with(SEARCH_REQUEST_ROUTING_KEY);
    }

    @Bean
    public Binding indexingRequestBinding(Queue indexingRequestQueue, DirectExchange aiDirectExchange) {
        return BindingBuilder.bind(indexingRequestQueue).to(aiDirectExchange).with(INDEXING_REQUEST_ROUTING_KEY);
    }

    @Bean
    public Binding indexingDlqBinding(Queue indexingDlq, DirectExchange aiDeadLetterExchange) {
        return BindingBuilder.bind(indexingDlq).to(aiDeadLetterExchange).with(INDEXING_DLQ_ROUTING_KEY);
    }

    @Bean
    public MessageConverter jacksonJsonMessageConverter() {
        JacksonJsonMessageConverter converter = new JacksonJsonMessageConverter();
        converter.setAlwaysConvertToInferredType(true);
        converter.setAssumeSupportedContentType(true);
        return converter;
    }

    @Bean
    public RabbitTemplate rabbitTemplate(ConnectionFactory connectionFactory, MessageConverter messageConverter) {
        RabbitTemplate template = new RabbitTemplate(connectionFactory);
        template.setMessageConverter(messageConverter);
        template.setReplyTimeout(searchReplyTimeoutMs);
        return template;
    }
}

package com.imagesearch.backend_java.tryon.dto.response;

import com.fasterxml.jackson.annotation.JsonInclude;
import lombok.Builder;
import lombok.Data;

import java.time.LocalDateTime;

@Data
@Builder
@JsonInclude(JsonInclude.Include.NON_NULL)
public class TryOnResponse {
    private String jobId;
    private Long historyId;
    private String status;
    private String resultImageUrl;
    private String errorMessage;
    private String category;
    private Long processingTimeMs;
    private LocalDateTime createdAt;
}

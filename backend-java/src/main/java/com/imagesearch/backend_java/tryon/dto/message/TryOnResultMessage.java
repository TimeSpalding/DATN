package com.imagesearch.backend_java.tryon.dto.message;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class TryOnResultMessage {
    private String jobId;
    private Long historyId;
    private String status;
    private String resultImagePath;
    private Long processingTimeMs;
    private String errorCode;
    private String errorMessage;
}

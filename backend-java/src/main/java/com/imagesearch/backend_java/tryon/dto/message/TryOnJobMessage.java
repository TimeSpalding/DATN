package com.imagesearch.backend_java.tryon.dto.message;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class TryOnJobMessage {
    private String jobId;
    private Long historyId;
    private Long userId;
    private String personImagePath;
    private String clothImagePath;
    private String category;
    private Integer seed;
    private Integer steps;
    private Double guidanceScale;
    private String maskMode;
}

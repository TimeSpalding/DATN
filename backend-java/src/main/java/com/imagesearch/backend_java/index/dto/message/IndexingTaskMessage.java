package com.imagesearch.backend_java.index.dto.message;

import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.util.List;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class IndexingTaskMessage {
    private Long jobId;
    private List<Long> imageIds;
    private String jobType;
}

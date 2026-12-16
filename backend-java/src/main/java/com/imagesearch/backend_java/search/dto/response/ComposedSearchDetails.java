package com.imagesearch.backend_java.search.dto.response;

import java.util.List;
import java.util.Map;

public record ComposedSearchDetails(
        Map<String, List<String>> keep,
        Map<String, List<String>> change,
        Map<String, List<String>> exclude,
        List<MatchIssue> closestMatchIssues,
        String matchMode,
        boolean closestAvailable,
        List<String> unverifiedClauses,
        List<Map<String, List<String>>> alternatives
) {
    public record MatchIssue(String attribute, String actual, String reason) {}
}

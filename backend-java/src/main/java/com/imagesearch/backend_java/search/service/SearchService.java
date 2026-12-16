package com.imagesearch.backend_java.search.service;

import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.image.entity.ImageEntity;
import com.imagesearch.backend_java.image.repository.ImageRepository;
import com.imagesearch.backend_java.image.security.ImageSecurityException;
import com.imagesearch.backend_java.image.security.ImageUploadSecurityValidator;
import com.imagesearch.backend_java.image.security.ValidatedImage;
import com.imagesearch.backend_java.image.service.ImageThumbnailService;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.search.common.SearchType;
import com.imagesearch.backend_java.search.config.SearchConfig;
import com.imagesearch.backend_java.search.dto.request.ComposedEmbeddingRequest;
import com.imagesearch.backend_java.search.dto.response.ImageSearchResponse;
import com.imagesearch.backend_java.search.dto.response.SearchResultItem;
import com.imagesearch.backend_java.search.dto.response.TextSearchResponse;
import com.imagesearch.backend_java.search.entity.ImageOcr;
import com.imagesearch.backend_java.search.entity.SearchHistory;
import com.imagesearch.backend_java.search.exception.ImageUploadException;
import com.imagesearch.backend_java.search.exception.SearchException;
import com.imagesearch.backend_java.search.repository.ImageOcrRepository;
import com.imagesearch.backend_java.search.repository.SearchHistoryRepository;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.function.Function;
import java.util.stream.Collectors;

@Service
@RequiredArgsConstructor
@Slf4j(topic = "SEARCH-SERVICE")
public class SearchService {
    private final MinIOService minIOService;
    private final ImageThumbnailService imageThumbnailService;
    private final ImageRepository imageRepository;
    private final ImageOcrRepository imageOcrRepository;
    private final SearchHistoryRepository searchHistoryRepository;
    private final UserRepository userRepository;
    private final AiEmbeddingClient aiEmbeddingClient;
    private final QdrantVectorService qdrantVectorService;
    private final SearchConfig searchConfig;
    private final ImageUploadSecurityValidator imageUploadSecurityValidator;

    public ImageSearchResponse searchByImage(MultipartFile image, String username, Integer limit, Integer page, Integer pageSize) {
        long startTime = System.currentTimeMillis();
        ValidatedImage validated = imageUploadSecurityValidator.validateAndSanitize(image, searchConfig.getMaxImageSizeBytes());
        SearchPageCriteria pageCriteria = resolvePageCriteria(limit, page, pageSize);

        String storagePath = uploadQueryImage(validated);
        String imageUrl = minIOService.getPresignedFileUrl(storagePath);

        try {
            ImageThumbnailService.ThumbnailResult thumbnail = imageThumbnailService.createThumbnail(
                    validated.sanitizedBytes(),
                    validated.width(),
                    validated.height(),
                    validated.sanitizedOriginalFilename(),
                    validated.detectedMimeType()
            );

            ImageEntity queryImage = ImageEntity.builder()
                    .uploadedBy(resolveUser(username))
                    .originalFileName(validated.sanitizedOriginalFilename())
                    .storagePath(storagePath)
                    .thumbnailPath(thumbnail.thumbnailPath())
                    .mimeType(validated.detectedMimeType())
                    .fileSize((long) validated.sanitizedBytes().length)
                    .width(thumbnail.width() != null ? thumbnail.width() : validated.width())
                    .height(thumbnail.height() != null ? thumbnail.height() : validated.height())
                    .indexStatus(null)
                    .indexedAt(null)
                    .build();
            queryImage = imageRepository.save(queryImage);

            AiEmbeddingClient.ImageSearchResult searchResult = aiEmbeddingClient.searchByImage(
                    storagePath,
                    null,
                    pageCriteria.limit(),
                    pageCriteria.offset(),
                    pageCriteria.pageSize()
            );
            log.info("[SearchByImage] Python returned {} page items (totalElements={})",
                    searchResult.getResults() != null ? searchResult.getResults().size() : 0,
                    searchResult.getTotalElements());

            List<SearchResultItem> results = buildResultsFromRanked(
                    searchResult.getResults(),
                    pageCriteria.offset(),
                    pageCriteria.pageSize()
            );
            long totalElements = resolveTotalElements(searchResult.getTotalElements(), pageCriteria.offset(), results.size());

            SearchHistory history = pageCriteria.page() == 0 ? saveHistory(
                    username,
                    SearchType.IMAGE_TO_IMAGE,
                    null,
                    storagePath,
                    queryImage.getId(),
                    startTime
            ) : null;

            ImageSearchResponse response = new ImageSearchResponse();
            response.setSearchId(history == null ? null : history.getId());
            response.setSearchType(SearchType.IMAGE_TO_IMAGE.name());
            response.setQueryImageUrl(imageUrl);
            response.setProcessingTimeMs(history == null ? System.currentTimeMillis() - startTime : history.getProcessingTimeMs());
            applyDbPagedMetadata(response, results, pageCriteria, totalElements);
            return response;
        } catch (IOException e) {
            throw new SearchException("VECTOR_SEARCH_ERROR", "Could not search vectors", HttpStatus.INTERNAL_SERVER_ERROR, e);
        } catch (SearchException e) {
            throw e;
        } catch (Exception e) {
            log.error(e.getMessage());
            throw new SearchException("SEARCH_ERROR", "Could not search by image", HttpStatus.INTERNAL_SERVER_ERROR, e);
        }
    }

    public ImageSearchResponse searchSimilarImage(Long imageId, String username, Integer limit, Integer page, Integer pageSize) {
        long startTime = System.currentTimeMillis();
        SearchPageCriteria pageCriteria = resolvePageCriteria(limit, page, pageSize);
        ImageEntity queryImage = imageRepository.findByIdAndDeletedFalse(imageId)
                .orElseThrow(() -> new SearchException("IMAGE_NOT_FOUND", "Image not found", HttpStatus.NOT_FOUND));

        try {
            AiEmbeddingClient.ImageSearchResult searchResult = aiEmbeddingClient.searchByImageId(
                    imageId,
                    pageCriteria.limit(),
                    pageCriteria.offset(),
                    pageCriteria.pageSize()
            );
            log.info("[SearchSimilar] Python returned {} page items (totalElements={})",
                    searchResult.getResults() != null ? searchResult.getResults().size() : 0,
                    searchResult.getTotalElements());

            List<SearchResultItem> results = buildResultsFromRanked(
                    searchResult.getResults(),
                    pageCriteria.offset(),
                    pageCriteria.pageSize()
            );
            long totalElements = resolveTotalElements(searchResult.getTotalElements(), pageCriteria.offset(), results.size());

            SearchHistory history = pageCriteria.page() == 0 ? saveHistory(
                    username,
                    SearchType.IMAGE_TO_IMAGE,
                    null,
                    queryImage.getStoragePath(),
                    queryImage.getId(),
                    startTime
            ) : null;

            ImageSearchResponse response = new ImageSearchResponse();
            response.setSearchId(history == null ? null : history.getId());
            response.setSearchType(SearchType.IMAGE_TO_IMAGE.name());
            response.setQueryImageUrl("/visual-search/v1/images/" + queryImage.getId());
            response.setProcessingTimeMs(history == null ? System.currentTimeMillis() - startTime : history.getProcessingTimeMs());
            applyDbPagedMetadata(response, results, pageCriteria, totalElements);
            return response;
        } catch (IOException e) {
            throw new SearchException("VECTOR_SEARCH_ERROR", "Could not search vectors", HttpStatus.INTERNAL_SERVER_ERROR, e);
        }
    }

    /**
     * Tìm kiếm lai (Composed Search): Kết hợp kiểu dáng từ ảnh + thuộc tính điều chỉnh từ text.
     */
    public ImageSearchResponse searchByComposed(
            MultipartFile image,
            Long imageId,
            String modificationText,
            Float imageWeight,
            String username,
            Integer limit,
            Integer page,
            Integer pageSize
    ) {
        return searchByComposed(image, imageId, modificationText, imageWeight, username, limit, page, pageSize, false);
    }

    public ImageSearchResponse searchByComposed(
            MultipartFile image,
            Long imageId,
            String modificationText,
            Float imageWeight,
            String username,
            Integer limit,
            Integer page,
            Integer pageSize,
            boolean includeClosest
    ) {
        long startTime = System.currentTimeMillis();
        if ((image == null || image.isEmpty()) && imageId == null) {
            throw new SearchException("IMAGE_REQUIRED", "Either image file or imageId must be provided", HttpStatus.BAD_REQUEST);
        }
        if (modificationText == null || modificationText.isBlank()) {
            throw new SearchException("TEXT_REQUIRED", "modificationText is required", HttpStatus.BAD_REQUEST);
        }
        SearchPageCriteria pageCriteria = resolvePageCriteria(limit, page, pageSize);

        try {
            ComposedEmbeddingRequest composedReq;
            String queryImageUrl;
            String queryStoragePath;
            Long queryImageId = imageId;

            if (imageId != null) {
                ImageEntity indexedImage = imageRepository.findByIdAndDeletedFalse(imageId)
                        .orElseThrow(() -> new SearchException("IMAGE_NOT_FOUND", "Image not found", HttpStatus.NOT_FOUND));

                List<Float> existingEmbedding = qdrantVectorService.getEmbeddingByPointId(imageId);

                if (existingEmbedding != null && !existingEmbedding.isEmpty()) {
                    composedReq = ComposedEmbeddingRequest.builder()
                            .imageEmbedding(existingEmbedding)
                            .modificationText(modificationText.trim())
                            .imageWeight(imageWeight != null ? imageWeight : 0.6f)
                            .build();
                } else {
                    composedReq = ComposedEmbeddingRequest.builder()
                            .storagePath(indexedImage.getStoragePath())
                            .modificationText(modificationText.trim())
                            .imageWeight(imageWeight != null ? imageWeight : 0.6f)
                            .build();
                }

                queryStoragePath = indexedImage.getStoragePath();
                queryImageUrl = "/visual-search/v1/images/" + indexedImage.getId();
            } else {
                ValidatedImage validated = imageUploadSecurityValidator.validateAndSanitize(image, searchConfig.getMaxImageSizeBytes());
                queryStoragePath = uploadQueryImage(validated);
                queryImageUrl = minIOService.getPresignedFileUrl(queryStoragePath);

                composedReq = ComposedEmbeddingRequest.builder()
                        .storagePath(queryStoragePath)
                        .modificationText(modificationText.trim())
                        .imageWeight(imageWeight != null ? imageWeight : 0.6f)
                        .build();

                ImageThumbnailService.ThumbnailResult thumbnail = imageThumbnailService.createThumbnail(
                        validated.sanitizedBytes(),
                        validated.width(),
                        validated.height(),
                        validated.sanitizedOriginalFilename(),
                        validated.detectedMimeType()
                );
                ImageEntity queryImage = ImageEntity.builder()
                        .uploadedBy(resolveUser(username))
                        .originalFileName(validated.sanitizedOriginalFilename())
                        .storagePath(queryStoragePath)
                        .thumbnailPath(thumbnail.thumbnailPath())
                        .mimeType(validated.detectedMimeType())
                        .fileSize((long) validated.sanitizedBytes().length)
                        .width(thumbnail.width() != null ? thumbnail.width() : validated.width())
                        .height(thumbnail.height() != null ? thumbnail.height() : validated.height())
                        .indexStatus(null)
                        .build();
                queryImageId = imageRepository.save(queryImage).getId();
            }

            composedReq.setIncludeClosest(includeClosest);
            AiEmbeddingClient.ComposedSearchResult searchResult = aiEmbeddingClient.getComposedSearchResults(
                    composedReq,
                    pageCriteria.limit(),
                    pageCriteria.offset(),
                    pageCriteria.pageSize(),
                    imageId
            );

            log.info("[Composed] Python returned {} page items (totalElements={})",
                    searchResult.getResults() != null ? searchResult.getResults().size() : 0,
                    searchResult.getTotalElements());

            List<SearchResultItem> results = buildResultsFromRanked(
                    searchResult.getResults(),
                    pageCriteria.offset(),
                    pageCriteria.pageSize()
            );
            long totalElements = resolveTotalElements(searchResult.getTotalElements(), pageCriteria.offset(), results.size());

            SearchHistory history = pageCriteria.page() == 0 && !includeClosest ? saveHistory(
                    username, SearchType.COMPOSED,
                    modificationText.trim(), queryStoragePath, imageId, startTime
            ) : null;

            ImageSearchResponse response = new ImageSearchResponse();
            response.setSearchId(history == null ? null : history.getId());
            response.setSearchType(SearchType.COMPOSED.name());
            response.setQueryImageUrl(queryImageUrl);
            response.setQueryImageId(queryImageId);
            response.setComposition(searchResult.getComposition());
            response.setProcessingTimeMs(history == null
                    ? System.currentTimeMillis() - startTime
                    : history.getProcessingTimeMs());
            applyDbPagedMetadata(response, results, pageCriteria, totalElements);
            return response;

        } catch (SearchException | ImageSecurityException e) {
            throw e;
        } catch (Exception e) {
            log.error("[Composed] Error: {}", e.getMessage(), e);
            throw new SearchException("COMPOSED_SEARCH_ERROR", "Could not perform composed search", HttpStatus.INTERNAL_SERVER_ERROR, e);
        }
    }

    private String uploadQueryImage(ValidatedImage validated) {
        try {
            return minIOService.uploadBytesWithExtension(
                    validated.sanitizedBytes(),
                    validated.canonicalExtension(),
                    validated.detectedMimeType()
            );
        } catch (Exception e) {
            log.error("Could not upload query image to MinIO", e);
            throw new ImageUploadException("Could not upload image", e);
        }
    }

    public TextSearchResponse searchByText(String query, String mode, String username, Integer limit, Integer page, Integer pageSize) {
        long startTime = System.currentTimeMillis();
        validateTextSearch(query, mode);
        SearchPageCriteria pageCriteria = resolvePageCriteria(limit, page, pageSize);

        if ("semantic".equalsIgnoreCase(mode)) {
            return searchTextSemantic(query.trim(), username, startTime, pageCriteria);
        }
        return searchTextOcr(query.trim(), username, startTime, pageCriteria);
    }

    private TextSearchResponse searchTextSemantic(String query, String username, long startTime, SearchPageCriteria pageCriteria) {
        try {
            log.info("[TextSemantic] Delegating to Python paginated search pipeline");
            AiEmbeddingClient.TextSearchResult searchResult = aiEmbeddingClient.searchByText(
                    query,
                    pageCriteria.limit(),
                    pageCriteria.offset(),
                    pageCriteria.pageSize()
            );
            log.info("[TextSemantic] Python returned {} page items (totalElements={})",
                    searchResult.getResults() != null ? searchResult.getResults().size() : 0,
                    searchResult.getTotalElements());

            List<SearchResultItem> results = buildResultsFromRanked(
                    searchResult.getResults(),
                    pageCriteria.offset(),
                    pageCriteria.pageSize()
            );
            long totalElements = resolveTotalElements(searchResult.getTotalElements(), pageCriteria.offset(), results.size());

            SearchHistory history = pageCriteria.page() == 0
                    ? saveHistory(username, SearchType.TEXT_SEMANTIC, query, null, null, startTime)
                    : null;
            return buildTextResponse(query, "semantic", SearchType.TEXT_SEMANTIC, history, results, pageCriteria, totalElements);
        } catch (IOException e) {
            throw new SearchException("AI_SERVICE_ERROR", "Could not create text embedding", HttpStatus.INTERNAL_SERVER_ERROR, e);
        }
    }

    private TextSearchResponse searchTextOcr(String query, String username, long startTime, SearchPageCriteria pageCriteria) {
        log.info("search OCR with query: {}", query);
        Page<ImageOcr> ocrPage = imageOcrRepository.findByExtractedTextContainingIgnoreCaseOrderByCreatedAtDesc(
                query,
                PageRequest.of(pageCriteria.page(), pageCriteria.pageSize())
        );

        List<Long> imageIds = ocrPage.getContent().stream()
                .map(ImageOcr::getImageId)
                .filter(Objects::nonNull)
                .distinct()
                .toList();

        List<SearchResultItem> results;
        if (imageIds.isEmpty()) {
            results = Collections.emptyList();
        } else {
            Map<Long, ImageEntity> imagesById = imageRepository.findAllByIdInAndDeletedFalse(imageIds).stream()
                    .collect(Collectors.toMap(ImageEntity::getId, Function.identity()));

            results = new ArrayList<>(imageIds.size());
            int rank = pageCriteria.offset() + 1;
            Set<Long> added = new HashSet<>();
            for (Long imageId : imageIds) {
                ImageEntity image = imagesById.get(imageId);
                if (image != null && added.add(imageId)) {
                    results.add(toSearchResultItem(image, null, rank++));
                }
            }
        }

        SearchHistory history = pageCriteria.page() == 0
                ? saveHistory(username, SearchType.TEXT_OCR, query, null, null, startTime)
                : null;
        return buildTextResponse(query, "ocr", SearchType.TEXT_OCR, history, results, pageCriteria, ocrPage.getTotalElements());
    }

    private SearchResultItem toSearchResultItem(ImageEntity image, Float score, int rank) {
        String imageProxyUrl = "/visual-search/v1/images/" + image.getId();

        return SearchResultItem.builder()
                .imageId(image.getId())
                .originalFilename(image.getOriginalFileName())
                .imageUrl(imageProxyUrl)
                .thumbnailUrl(imageProxyUrl)
                .similarityScore(score)
                .rankPosition(rank)
                .width(image.getWidth())
                .height(image.getHeight())
                .mimeType(image.getMimeType())
                .metadataAi(image.getMetadataAi())
                .build();
    }

    private SearchHistory saveHistory(
            String username,
            SearchType searchType,
            String queryText,
            String queryImagePath,
            Long queryImageId,
            long startTime
    ) {
        SearchHistory history = SearchHistory.builder()
                .userId(resolveUserId(username))
                .searchType(searchType)
                .queryText(queryText)
                .queryImagePath(queryImagePath)
                .queryImageId(queryImageId)
                .processingTimeMs(System.currentTimeMillis() - startTime)
                .build();
        return searchHistoryRepository.save(history);
    }

    private TextSearchResponse buildTextResponse(
            String query,
            String mode,
            SearchType searchType,
            SearchHistory history,
            List<SearchResultItem> pageResults,
            SearchPageCriteria pageCriteria,
            long totalElements
    ) {
        TextSearchResponse response = new TextSearchResponse();
        response.setSearchId(history == null ? null : history.getId());
        response.setSearchType(searchType.name());
        response.setQueryText(query);
        response.setMode(mode);
        response.setProcessingTimeMs(history == null ? null : history.getProcessingTimeMs());
        applyDbPagedMetadata(response, pageResults, pageCriteria, totalElements);
        return response;
    }

    private SearchPageCriteria resolvePageCriteria(Integer limit, Integer page, Integer pageSize) {
        int resolvedLimit = limit == null ? searchConfig.getMaxSearchLimit() : limit;
        int requestedPage = page == null ? searchConfig.getDefaultPage() : page;
        int resolvedPageSize = pageSize == null ? searchConfig.getDefaultPageSize() : pageSize;

        if (resolvedLimit <= 0) {
            throw new SearchException("INVALID_LIMIT", "Limit must be greater than 0", HttpStatus.BAD_REQUEST);
        }
        if (requestedPage < 0) {
            throw new SearchException("INVALID_PAGE", "Page must be greater than or equal to 0", HttpStatus.BAD_REQUEST);
        }
        if (resolvedPageSize <= 0 || resolvedPageSize > searchConfig.getMaxPageSize()) {
            throw new SearchException(
                    "INVALID_PAGE_SIZE",
                    "Page size must be between 1 and " + searchConfig.getMaxPageSize(),
                    HttpStatus.BAD_REQUEST
            );
        }

        int boundedLimit = Math.min(resolvedLimit, searchConfig.getMaxSearchLimit());
        int zeroBasedPage = requestedPage <= 1 ? 0 : requestedPage - 1;
        long rawOffset = (long) zeroBasedPage * resolvedPageSize;
        if (rawOffset > Integer.MAX_VALUE) {
            throw new SearchException("INVALID_PAGE", "Page offset exceeds supported bounds", HttpStatus.BAD_REQUEST);
        }

        return new SearchPageCriteria(boundedLimit, zeroBasedPage, resolvedPageSize, (int) rawOffset);
    }

    private void applyDbPagedMetadata(
            ImageSearchResponse response,
            List<SearchResultItem> pageResults,
            SearchPageCriteria pageCriteria,
            long totalElements
    ) {
        int totalPages = calculateTotalPages(totalElements, pageCriteria.pageSize());

        response.setResults(pageResults);
        response.setPage(pageCriteria.page());
        response.setSize(pageCriteria.pageSize());
        response.setTotalElements(totalElements);
        response.setTotalPages(totalPages);
        response.setFirst(pageCriteria.page() == 0);
        response.setLast(totalPages == 0 || pageCriteria.page() >= totalPages - 1);
    }

    private int calculateTotalPages(long totalElements, int pageSize) {
        return totalElements <= 0 ? 0 : (int) Math.ceil((double) totalElements / pageSize);
    }

    private long resolveTotalElements(Long reportedTotal, int offset, int fallbackCount) {
        if (reportedTotal != null) {
            return Math.max(0L, reportedTotal);
        }
        return fallbackCount <= 0 ? 0L : (long) offset + fallbackCount;
    }

    private void validateTextSearch(String query, String mode) {
        if (query == null || query.trim().isEmpty()) {
            throw new SearchException("QUERY_REQUIRED", "Query is required", HttpStatus.BAD_REQUEST);
        }
        if (mode == null || (!"semantic".equalsIgnoreCase(mode) && !"ocr".equalsIgnoreCase(mode))) {
            throw new SearchException("INVALID_MODE", "Mode must be semantic or ocr", HttpStatus.BAD_REQUEST);
        }
    }

    private Long resolveUserId(String username) {
        if (username == null) {
            return null;
        }
        return userRepository.findByUsername(username)
                .map(User::getId)
                .orElse(null);
    }

    private User resolveUser(String username) {
        if (username == null) {
            return null;
        }
        return userRepository.findByUsername(username).orElse(null);
    }

    private record SearchPageCriteria(int limit, int page, int pageSize, int offset) {
    }

    /**
     * Hydrate CHỈ tối đa pageSize bản ghi ImageEntity cho trang hiện tại từ PostgreSQL.
     */
    private List<SearchResultItem> buildResultsFromRanked(
            List<AiEmbeddingClient.RankedItem> ranked,
            int offset,
            int pageSize
    ) {
        if (ranked == null || ranked.isEmpty() || pageSize <= 0) {
            return Collections.emptyList();
        }

        List<AiEmbeddingClient.RankedItem> boundedPage = ranked.stream()
                .filter(Objects::nonNull)
                .filter(r -> r.getImageId() != null)
                .limit(pageSize)
                .toList();

        if (boundedPage.isEmpty()) {
            return Collections.emptyList();
        }

        List<Long> imageIds = boundedPage.stream()
                .map(AiEmbeddingClient.RankedItem::getImageId)
                .distinct()
                .toList();

        Map<Long, Float> scoreById = boundedPage.stream()
                .filter(r -> r.getScore() != null)
                .collect(Collectors.toMap(
                        AiEmbeddingClient.RankedItem::getImageId,
                        AiEmbeddingClient.RankedItem::getScore,
                        (a, b) -> a
                ));

        Map<Long, ImageEntity> imagesById = imageRepository.findAllByIdInAndDeletedFalse(imageIds)
                .stream()
                .collect(Collectors.toMap(ImageEntity::getId, Function.identity()));

        List<SearchResultItem> results = new ArrayList<>(imageIds.size());
        int rank = offset + 1;
        for (Long imgId : imageIds) {
            ImageEntity img = imagesById.get(imgId);
            if (img != null) {
                results.add(toSearchResultItem(img, scoreById.get(imgId), rank++));
            }
        }
        return results;
    }
}

package com.imagesearch.backend_java.search.exception;

import com.imagesearch.backend_java.image.security.ImageSecurityException;
import com.imagesearch.backend_java.search.controller.BookmarkController;
import com.imagesearch.backend_java.search.controller.SearchController;
import com.imagesearch.backend_java.search.controller.SearchHistoryController;
import com.imagesearch.backend_java.search.dto.BaseResponse;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.multipart.MaxUploadSizeExceededException;

@RestControllerAdvice(assignableTypes = {
        BookmarkController.class,
        SearchController.class,
        SearchHistoryController.class
})
@Slf4j
public class SearchExceptionHandler {

    @ExceptionHandler(SearchException.class)
    public ResponseEntity<BaseResponse<Void>> handleSearchException(SearchException exception) {
        log.warn("Search exception handled: status={}, code={}, message={}",
                exception.getStatus(), exception.getCode(), exception.getMessage());
        return ResponseEntity.status(exception.getStatus())
                .body(BaseResponse.error(exception.getCode(), exception.getMessage()));
    }

    @ExceptionHandler(ImageSecurityException.class)
    public ResponseEntity<BaseResponse<Void>> handleImageSecurityException(ImageSecurityException exception) {
        log.warn("Image upload security rejection in search: status={}, code={}, message={}",
                exception.getHttpStatus(), exception.getCode(), exception.getMessage());
        return ResponseEntity.status(exception.getHttpStatus())
                .body(BaseResponse.error(exception.getCode(), exception.getMessage()));
    }

    @ExceptionHandler(MaxUploadSizeExceededException.class)
    public ResponseEntity<BaseResponse<Void>> handleMaxUploadSizeExceeded(MaxUploadSizeExceededException exception) {
        log.warn("Upload size limit exceeded in search: {}", exception.getMessage());
        return ResponseEntity.status(HttpStatus.PAYLOAD_TOO_LARGE)
                .body(BaseResponse.error("FILE_TOO_LARGE", "Uploaded file exceeds maximum allowed size"));
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<BaseResponse<Void>> handleUnexpectedException(Exception exception) {
        log.error("Unexpected search API error", exception);
        return ResponseEntity.internalServerError()
                .body(BaseResponse.error("SEARCH_ERROR", "Could not process request"));
    }
}

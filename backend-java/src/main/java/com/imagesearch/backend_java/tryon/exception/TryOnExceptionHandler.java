package com.imagesearch.backend_java.tryon.exception;

import com.imagesearch.backend_java.image.security.ImageSecurityException;
import com.imagesearch.backend_java.search.dto.BaseResponse;
import com.imagesearch.backend_java.tryon.controller.TryOnController;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.multipart.support.MissingServletRequestPartException;

@RestControllerAdvice(assignableTypes = {TryOnController.class})
@Slf4j(topic = "TRYON-EXCEPTION-HANDLER")
public class TryOnExceptionHandler {

    @ExceptionHandler(TryOnException.class)
    public ResponseEntity<BaseResponse<Void>> handleTryOnException(TryOnException exception) {
        log.warn("Try-on exception handled: status={}, code={}, message={}",
                exception.getHttpStatus(), exception.getCode(), exception.getMessage());
        return ResponseEntity.status(exception.getHttpStatus())
                .body(BaseResponse.error(exception.getCode(), exception.getMessage()));
    }

    @ExceptionHandler(ImageSecurityException.class)
    public ResponseEntity<BaseResponse<Void>> handleImageSecurityException(ImageSecurityException exception) {
        log.warn("Try-on upload security rejection: status={}, code={}, message={}",
                exception.getHttpStatus(), exception.getCode(), exception.getMessage());
        return ResponseEntity.status(exception.getHttpStatus())
                .body(BaseResponse.error(exception.getCode(), exception.getMessage()));
    }

    @ExceptionHandler(MaxUploadSizeExceededException.class)
    public ResponseEntity<BaseResponse<Void>> handleMaxUploadSizeExceeded(MaxUploadSizeExceededException exception) {
        log.warn("Try-on upload exceeded max multipart limit: {}", exception.getMessage());
        return ResponseEntity.status(HttpStatus.PAYLOAD_TOO_LARGE)
                .body(BaseResponse.error("FILE_TOO_LARGE", "Uploaded file exceeds maximum allowed size"));
    }

    @ExceptionHandler(MissingServletRequestPartException.class)
    public ResponseEntity<BaseResponse<Void>> handleMissingPart(MissingServletRequestPartException exception) {
        log.warn("Try-on request missing part: {}", exception.getRequestPartName());
        return ResponseEntity.status(HttpStatus.BAD_REQUEST)
                .body(BaseResponse.error("IMAGE_REQUIRED", "Missing required file part: " + exception.getRequestPartName()));
    }

    @ExceptionHandler(Exception.class)
    public ResponseEntity<BaseResponse<Void>> handleUnexpectedException(Exception exception) {
        log.error("Unexpected Try-On API error", exception);
        return ResponseEntity.internalServerError()
                .body(BaseResponse.error("TRYON_ERROR", "Could not process try-on request"));
    }
}

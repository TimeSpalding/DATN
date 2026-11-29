package com.imagesearch.backend_java.image.security;

import lombok.Getter;
import org.springframework.http.HttpStatus;

@Getter
public class ImageSecurityException extends RuntimeException {
    private final String code;
    private final HttpStatus httpStatus;

    public ImageSecurityException(String code, String message, HttpStatus httpStatus) {
        super(message);
        this.code = code;
        this.httpStatus = httpStatus;
    }

    public ImageSecurityException(String code, String message, HttpStatus httpStatus, Throwable cause) {
        super(message, cause);
        this.code = code;
        this.httpStatus = httpStatus;
    }
}

package com.imagesearch.backend_java.ecommerce.dto;

import jakarta.validation.Valid;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import lombok.AllArgsConstructor;
import lombok.Builder;
import lombok.Data;
import lombok.NoArgsConstructor;

import java.math.BigDecimal;
import java.util.List;

@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class CreateProductRequest {

    @NotBlank(message = "Tên sản phẩm không được để trống")
    private String name;

    @NotBlank(message = "Mã danh mục không được để trống")
    private String categoryCode;

    private String subCategory;

    @Builder.Default
    private String gender = "unisex";

    @NotNull(message = "Giá bán không được để trống")
    @DecimalMin(value = "0.01", message = "Giá bán phải lớn hơn 0")
    private BigDecimal basePrice;

    @DecimalMin(value = "0.0", message = "Giá gốc không được âm")
    private BigDecimal originalPrice;

    private String material;

    private String origin;

    private String badge;

    private String description;

    private String image;

    private List<String> gallery;

    @Valid
    private List<CreateVariantRequest> variants;

    @Data
    @Builder
    @NoArgsConstructor
    @AllArgsConstructor
    public static class CreateVariantRequest {
        private String size;
        private String color;
        private String colorHex;

        @Min(value = 0, message = "Số lượng tồn kho không được âm")
        private Integer stockQuantity;

        @DecimalMin(value = "0.01", message = "Giá biến thể phải lớn hơn 0")
        private BigDecimal priceOverride;
    }
}

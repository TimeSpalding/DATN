package com.imagesearch.backend_java.ecommerce.service;

import com.imagesearch.backend_java.ecommerce.dto.*;
import com.imagesearch.backend_java.ecommerce.entity.Category;
import com.imagesearch.backend_java.ecommerce.entity.Product;
import com.imagesearch.backend_java.ecommerce.entity.ProductImage;
import com.imagesearch.backend_java.ecommerce.entity.ProductVariant;
import com.imagesearch.backend_java.ecommerce.enums.ProductStatus;
import com.imagesearch.backend_java.ecommerce.repository.CategoryRepository;
import com.imagesearch.backend_java.ecommerce.repository.ProductImageRepository;
import com.imagesearch.backend_java.ecommerce.repository.ProductRepository;
import com.imagesearch.backend_java.ecommerce.repository.ProductVariantRepository;
import com.imagesearch.backend_java.index.dto.PageResponse;
import jakarta.persistence.criteria.Join;
import jakarta.persistence.criteria.JoinType;
import jakarta.persistence.criteria.Predicate;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.data.domain.Sort;
import org.springframework.data.jpa.domain.Specification;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.text.DecimalFormat;
import java.text.DecimalFormatSymbols;
import java.util.*;
import java.util.stream.Collectors;

@Service
@RequiredArgsConstructor
@Slf4j
public class ProductService {

    private final ProductRepository productRepository;
    private final ProductVariantRepository productVariantRepository;
    private final ProductImageRepository productImageRepository;
    private final CategoryRepository categoryRepository;

    @Transactional(readOnly = true)
    public PageResponse<ProductSummaryDTO> getProducts(ProductFilterRequest request) {
        return queryProducts(request, false);
    }

    @Transactional(readOnly = true)
    public PageResponse<ProductSummaryDTO> getAdminProducts(ProductFilterRequest request, boolean includeInactive) {
        return queryProducts(request, includeInactive);
    }

    private PageResponse<ProductSummaryDTO> queryProducts(ProductFilterRequest request, boolean includeInactive) {
        int pageIndex = Math.max(0, request.getPage() > 0 ? request.getPage() - 1 : 0);
        int pageSize = Math.max(1, request.getLimit() > 0 ? request.getLimit() : 12);

        Sort sort = resolveSort(request.getSort());
        Pageable pageable = PageRequest.of(pageIndex, pageSize, sort);

        Specification<Product> spec = (root, query, cb) -> {
            List<Predicate> predicates = new ArrayList<>();
            if (!includeInactive) {
                predicates.add(cb.equal(root.get("status"), ProductStatus.ACTIVE));
            }

            // Category filter
            if (request.getCategory() != null && !request.getCategory().isBlank() && !request.getCategory().equalsIgnoreCase("all")) {
                predicates.add(cb.or(
                        cb.equal(root.get("category").get("code"), request.getCategory()),
                        cb.equal(root.get("subCategory"), request.getCategory())
                ));
            }

            // SubCategory filter
            if (request.getSubCategory() != null && !request.getSubCategory().isBlank()) {
                predicates.add(cb.equal(root.get("subCategory"), request.getSubCategory()));
            }

            // Gender filter
            if (request.getGender() != null && !request.getGender().isBlank() && !request.getGender().equalsIgnoreCase("all")) {
                predicates.add(cb.or(
                        cb.equal(root.get("gender"), request.getGender().toLowerCase()),
                        cb.equal(root.get("gender"), "unisex")
                ));
            }

            // Price range filter
            if (request.getMinPrice() != null && request.getMinPrice().compareTo(BigDecimal.ZERO) > 0) {
                predicates.add(cb.greaterThanOrEqualTo(root.get("basePrice"), request.getMinPrice()));
            }
            if (request.getMaxPrice() != null && request.getMaxPrice().compareTo(BigDecimal.ZERO) > 0) {
                predicates.add(cb.lessThanOrEqualTo(root.get("basePrice"), request.getMaxPrice()));
            }

            // Keyword search
            if (request.getSearch() != null && !request.getSearch().trim().isEmpty()) {
                String pattern = "%" + request.getSearch().trim().toLowerCase() + "%";
                predicates.add(cb.or(
                        cb.like(cb.lower(root.get("name")), pattern),
                        cb.like(cb.lower(root.get("sku")), pattern),
                        cb.like(cb.lower(root.get("description")), pattern),
                        cb.like(cb.lower(root.get("material")), pattern)
                ));
            }

            // Size filter
            if (request.getSize() != null && !request.getSize().isBlank() && !request.getSize().equalsIgnoreCase("all")) {
                Join<Product, ProductVariant> variantJoin = root.join("variants", JoinType.INNER);
                predicates.add(cb.equal(variantJoin.get("size"), request.getSize().toUpperCase()));
                predicates.add(cb.isTrue(variantJoin.get("active")));
                predicates.add(cb.greaterThan(variantJoin.get("stockQuantity"), 0));
                query.distinct(true);
            }

            return cb.and(predicates.toArray(new Predicate[0]));
        };

        Page<Product> pageResult = productRepository.findAll(spec, pageable);
        List<ProductSummaryDTO> dtoList = pageResult.getContent().stream()
                .map(this::mapToSummaryDTO)
                .collect(Collectors.toList());

        return PageResponse.of(dtoList, pageIndex, pageSize, pageResult.getTotalElements());
    }

    @Transactional(readOnly = true)
    public ProductDetailDTO getProductById(Long id) {
        Product product = productRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Product not found with id: " + id));
        if (product.getStatus() != ProductStatus.ACTIVE) {
            throw new IllegalArgumentException("Product not found with id: " + id);
        }
        return mapToDetailDTO(product);
    }

    @Transactional(readOnly = true)
    public ProductDetailDTO getAdminProductById(Long id) {
        Product product = productRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Product not found with id: " + id));
        return mapToDetailDTO(product);
    }

    @Transactional(readOnly = true)
    public ProductDetailDTO getProductBySku(String sku) {
        Product product = productRepository.findBySku(sku)
                .orElseThrow(() -> new IllegalArgumentException("Product not found with SKU: " + sku));
        if (product.getStatus() != ProductStatus.ACTIVE) {
            throw new IllegalArgumentException("Product not found with SKU: " + sku);
        }
        return mapToDetailDTO(product);
    }

    @Transactional(readOnly = true)
    public List<ProductSummaryDTO> getRelatedProducts(Long productId) {
        Product product = productRepository.findById(productId)
                .orElseThrow(() -> new IllegalArgumentException("Product not found with id: " + productId));
        if (product.getStatus() != ProductStatus.ACTIVE) {
            throw new IllegalArgumentException("Product not found with id: " + productId);
        }

        Pageable limit = PageRequest.of(0, 8);
        return productRepository.findRelatedProducts(product.getCategory(), product.getId(), limit)
                .stream()
                .map(this::mapToSummaryDTO)
                .collect(Collectors.toList());
    }

    private Sort resolveSort(String sortParam) {
        if (sortParam == null) {
            return Sort.by(Sort.Direction.DESC, "rating");
        }
        return switch (sortParam.toLowerCase()) {
            case "price-asc" -> Sort.by(Sort.Direction.ASC, "basePrice");
            case "price-desc" -> Sort.by(Sort.Direction.DESC, "basePrice");
            case "rating" -> Sort.by(Sort.Direction.DESC, "rating");
            case "newest" -> Sort.by(Sort.Direction.DESC, "createdAt");
            default -> Sort.by(Sort.Direction.DESC, "reviewsCount", "rating");
        };
    }

    public ProductSummaryDTO mapToSummaryDTO(Product product) {
        String primaryImage = resolvePrimaryImage(product);
        List<String> gallery = resolveGallery(product);
        List<ProductSummaryDTO.ColorOptionDTO> colors = resolveColors(product);
        List<ProductSummaryDTO.SizeOptionDTO> sizes = resolveSizes(product);
        boolean inStock = product.getVariants().stream()
                .anyMatch(v -> Boolean.TRUE.equals(v.getActive()) && v.getStockQuantity() > 0);

        return ProductSummaryDTO.builder()
                .id(product.getId())
                .sku(product.getSku())
                .name(product.getName())
                .category(product.getCategory() != null ? product.getCategory().getCode() : "general")
                .subCategory(product.getSubCategory())
                .gender(product.getGender())
                .price(formatPriceVnd(product.getBasePrice()))
                .rawPrice(product.getBasePrice())
                .originalPrice(product.getOriginalPrice())
                .discountPercent(product.getDiscountPercent())
                .badge(product.getBadge())
                .material(product.getMaterial())
                .origin(product.getOrigin())
                .image(primaryImage)
                .gallery(gallery)
                .colors(colors)
                .sizes(sizes)
                .rating(product.getRating())
                .reviewsCount(product.getReviewsCount())
                .featured(product.getFeatured())
                .inStock(inStock)
                .status(product.getStatus() != null ? product.getStatus().name() : ProductStatus.ACTIVE.name())
                .build();
    }

    public ProductDetailDTO mapToDetailDTO(Product product) {
        String primaryImage = resolvePrimaryImage(product);
        List<String> gallery = resolveGallery(product);
        List<ProductSummaryDTO.ColorOptionDTO> colors = resolveColors(product);
        List<ProductSummaryDTO.SizeOptionDTO> sizes = resolveSizes(product);
        boolean inStock = product.getVariants().stream()
                .anyMatch(v -> Boolean.TRUE.equals(v.getActive()) && v.getStockQuantity() > 0);

        List<VariantDTO> variantDTOs = product.getVariants().stream()
                .map(v -> VariantDTO.builder()
                        .id(v.getId())
                        .sku(v.getSku())
                        .size(v.getSize())
                        .color(v.getColor())
                        .colorHex(v.getColorHex())
                        .stockQuantity(v.getStockQuantity())
                        .priceOverride(v.getPriceOverride())
                        .active(v.getActive())
                        .build())
                .collect(Collectors.toList());

        List<ProductSummaryDTO> related = Collections.emptyList();
        try {
            Pageable limit = PageRequest.of(0, 4);
            related = productRepository.findRelatedProducts(product.getCategory(), product.getId(), limit)
                    .stream()
                    .map(this::mapToSummaryDTO)
                    .collect(Collectors.toList());
        } catch (Exception e) {
            log.warn("Failed to load related products for id: {}", product.getId(), e);
        }

        return ProductDetailDTO.builder()
                .id(product.getId())
                .sku(product.getSku())
                .name(product.getName())
                .description(product.getDescription())
                .category(product.getCategory() != null ? product.getCategory().getCode() : "general")
                .subCategory(product.getSubCategory())
                .gender(product.getGender())
                .price(formatPriceVnd(product.getBasePrice()))
                .rawPrice(product.getBasePrice())
                .originalPrice(product.getOriginalPrice())
                .discountPercent(product.getDiscountPercent())
                .badge(product.getBadge())
                .material(product.getMaterial())
                .origin(product.getOrigin())
                .image(primaryImage)
                .gallery(gallery)
                .colors(colors)
                .sizes(sizes)
                .variants(variantDTOs)
                .rating(product.getRating())
                .reviewsCount(product.getReviewsCount())
                .featured(product.getFeatured())
                .inStock(inStock)
                .status(product.getStatus() != null ? product.getStatus().name() : ProductStatus.ACTIVE.name())
                .relatedProducts(related)
                .build();
    }

    private String resolvePrimaryImage(Product product) {
        if (product.getProductImages() == null || product.getProductImages().isEmpty()) {
            return "/samples/cloth-1.jpg";
        }
        return product.getProductImages().stream()
                .filter(ProductImage::getIsPrimary)
                .findFirst()
                .map(ProductImage::getImageUrl)
                .orElse(product.getProductImages().get(0).getImageUrl());
    }

    private List<String> resolveGallery(Product product) {
        if (product.getProductImages() == null || product.getProductImages().isEmpty()) {
            return List.of("/samples/cloth-1.jpg");
        }
        return product.getProductImages().stream()
                .map(ProductImage::getImageUrl)
                .collect(Collectors.toList());
    }

    private List<ProductSummaryDTO.ColorOptionDTO> resolveColors(Product product) {
        Map<String, String> colorMap = new LinkedHashMap<>();
        for (ProductVariant v : product.getVariants()) {
            if (Boolean.TRUE.equals(v.getActive()) && v.getColor() != null && !v.getColor().isBlank()) {
                colorMap.putIfAbsent(v.getColor(), v.getColorHex() != null ? v.getColorHex() : "#111827");
            }
        }
        return colorMap.entrySet().stream()
                .map(e -> ProductSummaryDTO.ColorOptionDTO.builder().name(e.getKey()).hex(e.getValue()).build())
                .collect(Collectors.toList());
    }

    private List<ProductSummaryDTO.SizeOptionDTO> resolveSizes(Product product) {
        return product.getVariants().stream()
                .filter(v -> Boolean.TRUE.equals(v.getActive()))
                .map(v -> ProductSummaryDTO.SizeOptionDTO.builder()
                        .variantId(v.getId())
                        .size(v.getSize())
                        .color(v.getColor())
                        .stock(v.getStockQuantity())
                        .priceOverride(v.getPriceOverride())
                        .build())
                .collect(Collectors.toList());
    }

    public static String formatPriceVnd(BigDecimal price) {
        if (price == null) return "0₫";
        DecimalFormatSymbols symbols = new DecimalFormatSymbols(Locale.GERMAN);
        symbols.setGroupingSeparator('.');
        DecimalFormat df = new DecimalFormat("#,###", symbols);
        return df.format(price.longValue()) + "₫";
    }

    @Transactional
    public ProductDetailDTO createProduct(CreateProductRequest request) {
        if (request.getBasePrice() == null || request.getBasePrice().compareTo(BigDecimal.ZERO) <= 0) {
            throw new IllegalArgumentException("Giá bán phải lớn hơn 0");
        }
        if (request.getOriginalPrice() != null && request.getOriginalPrice().compareTo(request.getBasePrice()) < 0) {
            throw new IllegalArgumentException("Giá gốc không được nhỏ hơn giá bán");
        }

        Category category = categoryRepository.findByCode(request.getCategoryCode())
                .orElseGet(() -> {
                    Category newCat = Category.builder()
                            .code(request.getCategoryCode().toLowerCase(Locale.ROOT).replaceAll("\\s+", "-"))
                            .name(request.getCategoryCode())
                            .sortOrder(99)
                            .active(true)
                            .build();
                    return categoryRepository.save(newCat);
                });

        String baseSku = generateUniqueProductSku();
        Product product = Product.builder()
                .name(request.getName())
                .sku(baseSku)
                .category(category)
                .subCategory(request.getSubCategory())
                .gender(request.getGender() != null ? request.getGender() : "unisex")
                .basePrice(request.getBasePrice())
                .originalPrice(request.getOriginalPrice() != null ? request.getOriginalPrice() : request.getBasePrice())
                .material(request.getMaterial())
                .origin(request.getOrigin())
                .badge(request.getBadge())
                .description(request.getDescription())
                .status(ProductStatus.ACTIVE)
                .build();

        product.setProductImages(buildProductImages(product, request.getImage(), request.getGallery()));

        List<ProductVariant> variants = new ArrayList<>();
        Set<String> usedVariantSkus = new HashSet<>();
        if (request.getVariants() != null && !request.getVariants().isEmpty()) {
            int idx = 1;
            for (CreateProductRequest.CreateVariantRequest vr : request.getVariants()) {
                if (vr.getStockQuantity() != null && vr.getStockQuantity() < 0) {
                    throw new IllegalArgumentException("Số lượng tồn kho biến thể không được âm");
                }
                if (vr.getPriceOverride() != null && vr.getPriceOverride().compareTo(BigDecimal.ZERO) <= 0) {
                    throw new IllegalArgumentException("Giá biến thể phải lớn hơn 0");
                }
                String vSku = buildVariantSku(baseSku, vr.getSize(), vr.getColor(), idx++, usedVariantSkus);
                variants.add(ProductVariant.builder()
                        .product(product)
                        .sku(vSku)
                        .size(vr.getSize() != null && !vr.getSize().isBlank() ? vr.getSize().trim().toUpperCase(Locale.ROOT) : "FREESIZE")
                        .color(vr.getColor())
                        .colorHex(vr.getColorHex())
                        .stockQuantity(vr.getStockQuantity() != null ? vr.getStockQuantity() : 50)
                        .priceOverride(vr.getPriceOverride())
                        .active(true)
                        .build());
            }
        } else {
            variants.add(ProductVariant.builder()
                    .product(product)
                    .sku(buildVariantSku(baseSku, "STD", null, 1, usedVariantSkus))
                    .size("FREESIZE")
                    .color("Tiêu chuẩn")
                    .colorHex("#111827")
                    .stockQuantity(50)
                    .active(true)
                    .build());
        }
        product.setVariants(variants);

        Product saved = productRepository.save(product);
        log.info("Created product successfully with ID: {}, SKU: {}", saved.getId(), saved.getSku());
        return mapToDetailDTO(saved);
    }

    @Transactional
    public ProductDetailDTO updateProduct(Long id, UpdateProductRequest request) {
        Product product = productRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Product not found with id: " + id));

        if (request.getName() != null && !request.getName().isBlank()) product.setName(request.getName().trim());
        if (request.getCategoryCode() != null && !request.getCategoryCode().isBlank()) {
            Category category = categoryRepository.findByCode(request.getCategoryCode())
                    .orElseThrow(() -> new IllegalArgumentException("Category not found: " + request.getCategoryCode()));
            product.setCategory(category);
        }
        if (request.getSubCategory() != null) product.setSubCategory(request.getSubCategory());
        if (request.getGender() != null) product.setGender(request.getGender());

        if (request.getBasePrice() != null) {
            if (request.getBasePrice().compareTo(BigDecimal.ZERO) <= 0) {
                throw new IllegalArgumentException("Giá bán phải lớn hơn 0");
            }
            product.setBasePrice(request.getBasePrice());
        }
        if (request.getOriginalPrice() != null) {
            if (request.getOriginalPrice().compareTo(BigDecimal.ZERO) < 0) {
                throw new IllegalArgumentException("Giá gốc không được âm");
            }
            if (product.getBasePrice() != null && request.getOriginalPrice().compareTo(product.getBasePrice()) < 0) {
                throw new IllegalArgumentException("Giá gốc không được nhỏ hơn giá bán");
            }
            product.setOriginalPrice(request.getOriginalPrice());
        }

        if (request.getMaterial() != null) product.setMaterial(request.getMaterial());
        if (request.getOrigin() != null) product.setOrigin(request.getOrigin());
        if (request.getBadge() != null) product.setBadge(request.getBadge());
        if (request.getDescription() != null) product.setDescription(request.getDescription());
        if (request.getFeatured() != null) product.setFeatured(request.getFeatured());
        if (request.getStatus() != null && !request.getStatus().isBlank()) {
            try {
                product.setStatus(ProductStatus.valueOf(request.getStatus().trim().toUpperCase(Locale.ROOT)));
            } catch (IllegalArgumentException e) {
                throw new IllegalArgumentException("Trạng thái sản phẩm không hợp lệ: " + request.getStatus());
            }
        }

        if (request.getImage() != null || request.getGallery() != null) {
            String primaryUrl = request.getImage() != null ? request.getImage() : resolvePrimaryImage(product);
            List<ProductImage> nextImages = buildProductImages(product, primaryUrl, request.getGallery());
            product.getProductImages().clear();
            product.getProductImages().addAll(nextImages);
        }

        if (request.getVariants() != null) {
            Map<Long, ProductVariant> existingById = new HashMap<>();
            Set<String> usedSkus = new HashSet<>();
            for (ProductVariant existing : product.getVariants()) {
                if (existing.getId() != null) {
                    existingById.put(existing.getId(), existing);
                }
                if (existing.getSku() != null) {
                    usedSkus.add(existing.getSku());
                }
            }

            int seq = product.getVariants().size() + 1;
            for (UpdateProductRequest.UpdateVariantRequest vr : request.getVariants()) {
                if (vr.getStockQuantity() != null && vr.getStockQuantity() < 0) {
                    throw new IllegalArgumentException("Số lượng tồn kho không được âm");
                }
                if (vr.getPriceOverride() != null && vr.getPriceOverride().compareTo(BigDecimal.ZERO) <= 0) {
                    throw new IllegalArgumentException("Giá biến thể phải lớn hơn 0");
                }

                if (vr.getId() != null && existingById.containsKey(vr.getId())) {
                    ProductVariant existing = existingById.get(vr.getId());
                    if (vr.getSize() != null && !vr.getSize().isBlank()) {
                        existing.setSize(vr.getSize().trim().toUpperCase(Locale.ROOT));
                    }
                    if (vr.getColor() != null) existing.setColor(vr.getColor());
                    if (vr.getColorHex() != null) existing.setColorHex(vr.getColorHex());
                    if (vr.getStockQuantity() != null) existing.setStockQuantity(vr.getStockQuantity());
                    if (vr.getPriceOverride() != null) existing.setPriceOverride(vr.getPriceOverride());
                    if (vr.getActive() != null) existing.setActive(vr.getActive());
                } else {
                    String vSku = buildVariantSku(product.getSku(), vr.getSize(), vr.getColor(), seq++, usedSkus);
                    product.getVariants().add(ProductVariant.builder()
                            .product(product)
                            .sku(vSku)
                            .size(vr.getSize() != null && !vr.getSize().isBlank() ? vr.getSize().trim().toUpperCase(Locale.ROOT) : "FREESIZE")
                            .color(vr.getColor())
                            .colorHex(vr.getColorHex())
                            .stockQuantity(vr.getStockQuantity() != null ? vr.getStockQuantity() : 0)
                            .priceOverride(vr.getPriceOverride())
                            .active(vr.getActive() != null ? vr.getActive() : true)
                            .build());
                }
            }
        }

        Product saved = productRepository.save(product);
        log.info("Updated product successfully with ID: {}", saved.getId());
        return mapToDetailDTO(saved);
    }

    @Transactional
    public void deleteProduct(Long id) {
        Product product = productRepository.findById(id)
                .orElseThrow(() -> new IllegalArgumentException("Product not found with id: " + id));
        product.setStatus(ProductStatus.INACTIVE);
        productRepository.save(product);
        log.info("Deactivated product with ID: {}", id);
    }

    @Transactional(readOnly = true)
    public PageResponse<InventoryItemDTO> getInventory(boolean lowStockOnly, int page, int size) {
        int pageIndex = Math.max(0, page);
        int pageSize = Math.max(1, size);
        Pageable pageable = PageRequest.of(pageIndex, pageSize);

        Page<ProductVariant> variantsPage = productVariantRepository.findInventoryVariants(lowStockOnly, pageable);
        List<InventoryItemDTO> dtoList = variantsPage.getContent().stream()
                .map(v -> {
                    Product p = v.getProduct();
                    BigDecimal effectivePrice = v.getPriceOverride() != null ? v.getPriceOverride() : p.getBasePrice();
                    String img = resolvePrimaryImage(p);
                    return InventoryItemDTO.builder()
                            .variantId(v.getId())
                            .productId(p.getId())
                            .productName(p.getName())
                            .productSku(p.getSku())
                            .variantSku(v.getSku())
                            .size(v.getSize())
                            .color(v.getColor())
                            .colorHex(v.getColorHex())
                            .stockQuantity(v.getStockQuantity())
                            .effectivePrice(effectivePrice)
                            .active(v.getActive())
                            .lowStock(v.getStockQuantity() <= 10)
                            .primaryImage(img)
                            .build();
                })
                .collect(Collectors.toList());

        return PageResponse.of(dtoList, pageIndex, pageSize, variantsPage.getTotalElements());
    }

    @Transactional
    public InventoryItemDTO updateInventory(Long variantId, UpdateInventoryRequest request) {
        ProductVariant variant = productVariantRepository.findByIdWithLock(variantId)
                .orElseThrow(() -> new IllegalArgumentException("Variant not found with id: " + variantId));

        if (request.getStockQuantity() != null) {
            if (request.getStockQuantity() < 0) {
                throw new IllegalArgumentException("Số lượng tồn kho không được âm");
            }
            variant.setStockQuantity(request.getStockQuantity());
        } else if (request.getDeltaQuantity() != null) {
            int newQty;
            try {
                newQty = Math.addExact(variant.getStockQuantity(), request.getDeltaQuantity());
            } catch (ArithmeticException ex) {
                throw new IllegalArgumentException("Số lượng tồn kho sau điều chỉnh vượt quá giới hạn");
            }
            if (newQty < 0) {
                throw new IllegalStateException("Số lượng tồn kho sau điều chỉnh không thể âm (hiện tại: " + variant.getStockQuantity() + ")");
            }
            variant.setStockQuantity(newQty);
        }

        if (request.getPriceOverride() != null) {
            if (request.getPriceOverride().compareTo(BigDecimal.ZERO) <= 0) {
                throw new IllegalArgumentException("Giá điều chỉnh phải lớn hơn 0");
            }
            variant.setPriceOverride(request.getPriceOverride());
        }
        if (request.getActive() != null) {
            variant.setActive(request.getActive());
        }

        ProductVariant saved = productVariantRepository.save(variant);
        Product p = saved.getProduct();
        BigDecimal effectivePrice = saved.getPriceOverride() != null ? saved.getPriceOverride() : p.getBasePrice();
        log.info("Updated inventory for variant ID: {}, new stock: {}", variantId, saved.getStockQuantity());

        return InventoryItemDTO.builder()
                .variantId(saved.getId())
                .productId(p.getId())
                .productName(p.getName())
                .productSku(p.getSku())
                .variantSku(saved.getSku())
                .size(saved.getSize())
                .color(saved.getColor())
                .colorHex(saved.getColorHex())
                .stockQuantity(saved.getStockQuantity())
                .effectivePrice(effectivePrice)
                .active(saved.getActive())
                .lowStock(saved.getStockQuantity() <= 10)
                .primaryImage(resolvePrimaryImage(p))
                .build();
    }

    public long countLowStockVariants(int threshold) {
        return productVariantRepository.countLowStock(threshold);
    }

    private String generateUniqueProductSku() {
        String candidate;
        do {
            candidate = "PRD-" + UUID.randomUUID().toString().replace("-", "").substring(0, 8).toUpperCase(Locale.ROOT);
        } while (productRepository.existsBySku(candidate));
        return candidate;
    }

    private String buildVariantSku(String baseSku, String size, String color, int index, Set<String> usedSkus) {
        String cleanSize = (size != null && !size.isBlank())
                ? size.trim().toUpperCase(Locale.ROOT).replaceAll("[^A-Z0-9_-]", "")
                : "STD";
        if (cleanSize.isEmpty()) {
            cleanSize = "STD";
        }
        String cleanColor = (color != null && !color.isBlank())
                ? color.trim().toUpperCase(Locale.ROOT).replaceAll("[^A-Z0-9_-]", "")
                : "";
        String raw = baseSku + "-" + cleanSize + (cleanColor.isEmpty() ? "" : "-" + cleanColor);

        int seq = index;
        String candidate;
        do {
            String suffix = "-" + seq;
            int maxPrefix = 120 - suffix.length();
            String prefix = raw.length() > maxPrefix ? raw.substring(0, maxPrefix) : raw;
            candidate = prefix + suffix;
            seq++;
        } while (usedSkus.contains(candidate) || productVariantRepository.findBySku(candidate).isPresent());

        usedSkus.add(candidate);
        return candidate;
    }

    private List<ProductImage> buildProductImages(Product product, String primaryImage, List<String> gallery) {
        List<ProductImage> images = new ArrayList<>();
        if (primaryImage != null && !primaryImage.isBlank()) {
            images.add(ProductImage.builder()
                    .product(product)
                    .imageUrl(primaryImage.trim())
                    .isPrimary(true)
                    .sortOrder(0)
                    .build());
        }
        if (gallery != null) {
            int order = images.isEmpty() ? 0 : 1;
            for (String gUrl : gallery) {
                if (gUrl != null && !gUrl.isBlank()) {
                    String trimmed = gUrl.trim();
                    boolean duplicate = images.stream().anyMatch(img -> img.getImageUrl().equals(trimmed));
                    if (!duplicate) {
                        images.add(ProductImage.builder()
                                .product(product)
                                .imageUrl(trimmed)
                                .isPrimary(images.isEmpty())
                                .sortOrder(order++)
                                .build());
                    }
                }
            }
        }
        return images;
    }
}

package com.imagesearch.backend_java.ecommerce.service;

import com.imagesearch.backend_java.auth.common.UserRole;
import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.ecommerce.dto.CheckoutRequest;
import com.imagesearch.backend_java.ecommerce.dto.OrderDTO;
import com.imagesearch.backend_java.ecommerce.dto.OrderItemDTO;
import com.imagesearch.backend_java.ecommerce.dto.UpdateOrderStatusRequest;
import com.imagesearch.backend_java.ecommerce.entity.*;
import com.imagesearch.backend_java.ecommerce.enums.OrderStatus;
import com.imagesearch.backend_java.ecommerce.enums.PaymentMethod;
import com.imagesearch.backend_java.ecommerce.enums.PaymentStatus;
import com.imagesearch.backend_java.ecommerce.enums.ProductStatus;
import com.imagesearch.backend_java.ecommerce.repository.CartRepository;
import com.imagesearch.backend_java.ecommerce.repository.OrderRepository;
import com.imagesearch.backend_java.ecommerce.repository.ProductVariantRepository;
import com.imagesearch.backend_java.index.dto.PageResponse;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Pageable;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.security.SecureRandom;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.EnumSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.stream.Collectors;

@Service
@RequiredArgsConstructor
@Slf4j
public class OrderService {

    private static final BigDecimal FREE_SHIPPING_THRESHOLD = BigDecimal.valueOf(500000);
    private static final BigDecimal STANDARD_SHIPPING_FEE = BigDecimal.valueOf(30000);
    private static final BigDecimal EXPRESS_EXTRA_FEE = BigDecimal.valueOf(20000);
    private static final String ORDER_CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    private static final DateTimeFormatter ORDER_DATE_FMT = DateTimeFormatter.ofPattern("yyMMdd");

    private static final Map<OrderStatus, Set<OrderStatus>> ALLOWED_ORDER_TRANSITIONS = createOrderTransitions();

    private final OrderRepository orderRepository;
    private final ProductVariantRepository productVariantRepository;
    private final CartRepository cartRepository;
    private final UserRepository userRepository;
    private final SecureRandom random = new SecureRandom();

    private static Map<OrderStatus, Set<OrderStatus>> createOrderTransitions() {
        Map<OrderStatus, Set<OrderStatus>> map = new EnumMap<>(OrderStatus.class);
        map.put(OrderStatus.PENDING, EnumSet.of(OrderStatus.CONFIRMED, OrderStatus.PROCESSING, OrderStatus.CANCELLED));
        map.put(OrderStatus.CONFIRMED, EnumSet.of(OrderStatus.PROCESSING, OrderStatus.SHIPPING, OrderStatus.CANCELLED));
        map.put(OrderStatus.PROCESSING, EnumSet.of(OrderStatus.SHIPPING, OrderStatus.CANCELLED));
        map.put(OrderStatus.SHIPPING, EnumSet.of(OrderStatus.DELIVERED));
        map.put(OrderStatus.DELIVERED, EnumSet.noneOf(OrderStatus.class));
        map.put(OrderStatus.CANCELLED, EnumSet.noneOf(OrderStatus.class));
        return map;
    }

    @Transactional
    public OrderDTO checkout(String username, CheckoutRequest request) {
        log.info("Processing checkout for user: {}, recipient: {}", username, request.getRecipientName());

        boolean orderedFromCart = (request.getItems() == null || request.getItems().isEmpty());
        boolean lockUser = orderedFromCart || Boolean.TRUE.equals(request.getClearCart());

        User user = null;
        if (username != null && !username.isBlank()) {
            user = lockUser
                    ? userRepository.findByUsernameWithLock(username).orElse(null)
                    : userRepository.findByUsername(username).orElse(null);
        }

        // Merge duplicate variantIds and sort ascending to prevent deadlocks and duplicate oversells
        Map<Long, Integer> mergedQuantities = new TreeMap<>();

        if (!orderedFromCart) {
            for (CheckoutRequest.CheckoutItemRequest itemReq : request.getItems()) {
                if (itemReq.getVariantId() == null) {
                    throw new IllegalArgumentException("Mã biến thể sản phẩm không được để trống");
                }
                if (itemReq.getQuantity() == null || itemReq.getQuantity() < 1) {
                    throw new IllegalArgumentException("Số lượng sản phẩm phải lớn hơn hoặc bằng 1");
                }
                mergedQuantities.merge(itemReq.getVariantId(), itemReq.getQuantity(), OrderService::safeAddQty);
            }
        } else if (user != null) {
            Cart cart = cartRepository.findByUser(user).orElse(null);
            if (cart != null && !cart.getItems().isEmpty()) {
                for (CartItem ci : cart.getItems()) {
                    if (ci.getQuantity() == null || ci.getQuantity() < 1) {
                        throw new IllegalArgumentException("Số lượng sản phẩm trong giỏ hàng không hợp lệ");
                    }
                    mergedQuantities.merge(ci.getVariant().getId(), ci.getQuantity(), OrderService::safeAddQty);
                }
            }
        }

        if (mergedQuantities.isEmpty()) {
            throw new IllegalArgumentException("Giỏ hàng rỗng. Không thể tiến hành đặt hàng.");
        }

        PaymentMethod paymentMethod = parsePaymentMethod(request.getPaymentMethod());
        String shippingMethod = normalizeAndValidateShippingMethod(request.getShippingMethod());
        CouponEvaluation coupon = evaluateCoupon(request.getCouponCode());

        String orderNumber = generateUniqueOrderNumber();
        Order order = Order.builder()
                .user(user)
                .orderNumber(orderNumber)
                .recipientName(request.getRecipientName())
                .phoneNumber(request.getPhoneNumber())
                .shippingAddress(request.getShippingAddress())
                .notes(request.getNotes())
                .paymentMethod(paymentMethod)
                .orderStatus(OrderStatus.PENDING)
                .paymentStatus(PaymentStatus.PENDING)
                .shippingFee(BigDecimal.ZERO)
                .discountAmount(BigDecimal.ZERO)
                .trackingNumber("VNPOST-" + (1000000 + random.nextInt(9000000)))
                .estimatedDelivery(LocalDate.now().plusDays(3))
                .items(new ArrayList<>())
                .build();

        BigDecimal subtotal = BigDecimal.ZERO;

        for (Map.Entry<Long, Integer> entry : mergedQuantities.entrySet()) {
            Long variantId = entry.getKey();
            Integer quantity = entry.getValue();

            ProductVariant variant = productVariantRepository.findByIdWithLock(variantId)
                    .orElseThrow(() -> new IllegalArgumentException("Không tìm thấy biến thể sản phẩm: " + variantId));

            Product product = variant.getProduct();
            if (!Boolean.TRUE.equals(variant.getActive()) || product == null || product.getStatus() != ProductStatus.ACTIVE) {
                throw new IllegalStateException("Sản phẩm '" + (product != null ? product.getName() : variantId) + "' hiện không còn mở bán.");
            }

            if (variant.getStockQuantity() < quantity) {
                throw new IllegalStateException(String.format(
                        "Sản phẩm '%s' (Size %s, Màu %s) chỉ còn %d sản phẩm trong kho. Yêu cầu: %d.",
                        product.getName(),
                        variant.getSize(),
                        variant.getColor(),
                        variant.getStockQuantity(),
                        quantity
                ));
            }

            variant.setStockQuantity(variant.getStockQuantity() - quantity);
            productVariantRepository.save(variant);

            BigDecimal unitPrice = variant.getPriceOverride() != null ? variant.getPriceOverride() : product.getBasePrice();
            BigDecimal itemSubtotal = unitPrice.multiply(BigDecimal.valueOf(quantity));
            subtotal = subtotal.add(itemSubtotal);

            String imageUrl = resolvePrimaryImageUrl(product);

            OrderItem orderItem = OrderItem.builder()
                    .order(order)
                    .variant(variant)
                    .productName(product.getName())
                    .productSku(variant.getSku())
                    .variantSize(variant.getSize())
                    .variantColor(variant.getColor())
                    .imageUrl(imageUrl)
                    .quantity(quantity)
                    .unitPrice(unitPrice)
                    .subtotal(itemSubtotal)
                    .build();

            order.getItems().add(orderItem);
        }

        BigDecimal discountAmount = coupon.percentDiscount
                ? subtotal.multiply(BigDecimal.TEN).divide(BigDecimal.valueOf(100), 0, RoundingMode.HALF_UP)
                : BigDecimal.ZERO;

        BigDecimal baseShipping = (subtotal.compareTo(FREE_SHIPPING_THRESHOLD) >= 0 || coupon.freeStandardShipping)
                ? BigDecimal.ZERO
                : STANDARD_SHIPPING_FEE;
        BigDecimal shippingFee = "express".equals(shippingMethod)
                ? baseShipping.add(EXPRESS_EXTRA_FEE)
                : baseShipping;

        BigDecimal total = subtotal.subtract(discountAmount).add(shippingFee);
        if (total.compareTo(BigDecimal.ZERO) < 0) {
            total = BigDecimal.ZERO;
        }

        order.setSubtotal(subtotal);
        order.setDiscountAmount(discountAmount);
        order.setShippingFee(shippingFee);
        order.setTotalAmount(total);

        Order savedOrder = orderRepository.save(order);
        log.info("Order placed successfully with orderNumber: {}, total: {}", orderNumber, total);

        if (user != null && (Boolean.TRUE.equals(request.getClearCart()) || orderedFromCart)) {
            cartRepository.findByUser(user).ifPresent(cart -> {
                cart.getItems().clear();
                cartRepository.saveAndFlush(cart);
            });
        }

        return mapToOrderDTO(savedOrder);
    }

    @Transactional(readOnly = true)
    public PageResponse<OrderDTO> getUserOrders(String username, int page, int size) {
        User user = userRepository.findByUsername(username)
                .orElseThrow(() -> new IllegalArgumentException("User not found: " + username));

        int pageIndex = Math.max(0, page);
        int pageSize = Math.max(1, size);
        Pageable pageable = PageRequest.of(pageIndex, pageSize);

        Page<Order> orderPage = orderRepository.findByUserOrderByCreatedAtDesc(user, pageable);
        List<OrderDTO> dtoList = orderPage.getContent().stream()
                .map(this::mapToOrderDTO)
                .collect(Collectors.toList());

        return PageResponse.of(dtoList, pageIndex, pageSize, orderPage.getTotalElements());
    }

    @Transactional(readOnly = true)
    public OrderDTO getOrderByNumber(String username, String orderNumber) {
        if (username == null || username.isBlank()) {
            throw new SecurityException("Vui lòng đăng nhập để xem thông tin đơn hàng");
        }

        Order order = orderRepository.findByOrderNumber(orderNumber)
                .orElseThrow(() -> new IllegalArgumentException("Không tìm thấy đơn hàng: " + orderNumber));

        User caller = userRepository.findByUsername(username).orElse(null);
        boolean isAdmin = caller != null && caller.getRole() == UserRole.ADMIN;
        boolean isOwner = order.getUser() != null && order.getUser().getUsername().equals(username);

        if (!isAdmin && !isOwner) {
            throw new SecurityException("Không có quyền truy cập đơn hàng này");
        }

        return mapToOrderDTO(order);
    }

    @Transactional
    public OrderDTO cancelOrderByCustomer(String username, String orderIdentifier) {
        if (username == null || username.isBlank()) {
            throw new SecurityException("Vui lòng đăng nhập để hủy đơn hàng");
        }

        User caller = userRepository.findByUsername(username)
                .orElseThrow(() -> new SecurityException("Không tìm thấy tài khoản người dùng"));

        Order order = findOrderWithLockByIdentifier(orderIdentifier);

        boolean isAdmin = caller.getRole() == UserRole.ADMIN;
        boolean isOwner = order.getUser() != null && order.getUser().getUsername().equals(username);
        if (!isAdmin && !isOwner) {
            throw new SecurityException("Bạn không có quyền hủy đơn hàng này");
        }

        if (order.getOrderStatus() != OrderStatus.PENDING) {
            throw new IllegalStateException("Chỉ có thể hủy đơn hàng đang ở trạng thái chờ xác nhận");
        }

        order.setOrderStatus(OrderStatus.CANCELLED);
        restoreOrderStock(order);

        Order saved = orderRepository.save(order);
        log.info("Order {} cancelled by user {}", saved.getOrderNumber(), username);
        return mapToOrderDTO(saved);
    }

    @Transactional(readOnly = true)
    public PageResponse<OrderDTO> getAllOrders(int page, int size) {
        return getAllOrders(page, size, null);
    }

    @Transactional(readOnly = true)
    public PageResponse<OrderDTO> getAllOrders(int page, int size, String statusFilter) {
        int pageIndex = Math.max(0, page);
        int pageSize = Math.max(1, size);
        Pageable pageable = PageRequest.of(pageIndex, pageSize);

        Page<Order> orderPage;
        if (statusFilter != null && !statusFilter.isBlank() && !"all".equalsIgnoreCase(statusFilter)) {
            OrderStatus status = parseOrderStatus(statusFilter);
            orderPage = orderRepository.findByOrderStatusOrderByCreatedAtDesc(status, pageable);
        } else {
            orderPage = orderRepository.findAllByOrderByCreatedAtDesc(pageable);
        }

        List<OrderDTO> dtoList = orderPage.getContent().stream()
                .map(this::mapToOrderDTO)
                .collect(Collectors.toList());

        return PageResponse.of(dtoList, pageIndex, pageSize, orderPage.getTotalElements());
    }

    @Transactional
    public OrderDTO updateOrderStatus(Long orderId, UpdateOrderStatusRequest request) {
        Order order = orderRepository.findByIdWithLock(orderId)
                .orElseThrow(() -> new IllegalArgumentException("Order not found with id: " + orderId));

        if (request.getOrderStatus() != null && !request.getOrderStatus().isBlank()) {
            OrderStatus currentStatus = order.getOrderStatus();
            OrderStatus targetStatus = parseOrderStatus(request.getOrderStatus());
            if (targetStatus == currentStatus) {
                if (currentStatus == OrderStatus.CANCELLED) {
                    throw new IllegalStateException("Đơn hàng đã bị hủy trước đó");
                }
            } else {
                Set<OrderStatus> allowed = ALLOWED_ORDER_TRANSITIONS.getOrDefault(currentStatus, Set.of());
                if (!allowed.contains(targetStatus)) {
                    throw new IllegalStateException(
                            "Không thể chuyển trạng thái đơn hàng từ " + currentStatus + " sang " + targetStatus
                    );
                }

                if (targetStatus == OrderStatus.CANCELLED) {
                    restoreOrderStock(order);
                }
                order.setOrderStatus(targetStatus);
            }
        }

        if (request.getPaymentStatus() != null && !request.getPaymentStatus().isBlank()) {
            PaymentStatus currentPayment = order.getPaymentStatus();
            PaymentStatus targetPayment = parsePaymentStatus(request.getPaymentStatus());
            validatePaymentStatusTransition(currentPayment, targetPayment, order.getOrderStatus());
            order.setPaymentStatus(targetPayment);
        } else if (order.getOrderStatus() == OrderStatus.DELIVERED
                && order.getPaymentMethod() == PaymentMethod.COD
                && order.getPaymentStatus() == PaymentStatus.PENDING) {
            order.setPaymentStatus(PaymentStatus.PAID);
        }

        if (request.getTrackingNumber() != null && !request.getTrackingNumber().isBlank()) {
            order.setTrackingNumber(request.getTrackingNumber().trim());
        }

        return mapToOrderDTO(orderRepository.save(order));
    }

    private Order findOrderWithLockByIdentifier(String identifier) {
        if (identifier == null || identifier.isBlank()) {
            throw new IllegalArgumentException("Mã đơn hàng không hợp lệ");
        }
        String trimmed = identifier.trim();
        return orderRepository.findByOrderNumberWithLock(trimmed)
                .or(() -> {
                    if (trimmed.chars().allMatch(Character::isDigit)) {
                        try {
                            return orderRepository.findByIdWithLock(Long.parseLong(trimmed));
                        } catch (NumberFormatException ignored) {
                            return java.util.Optional.empty();
                        }
                    }
                    return java.util.Optional.empty();
                })
                .orElseThrow(() -> new IllegalArgumentException("Không tìm thấy đơn hàng: " + trimmed));
    }

    private static int safeAddQty(int a, int b) {
        try {
            return Math.addExact(a, b);
        } catch (ArithmeticException ex) {
            throw new IllegalArgumentException("Số lượng sản phẩm vượt quá giới hạn");
        }
    }

    private void restoreOrderStock(Order order) {
        Map<Long, Integer> quantitiesByVariant = new TreeMap<>();
        for (OrderItem item : order.getItems()) {
            if (item.getVariant() != null && item.getVariant().getId() != null && item.getQuantity() != null && item.getQuantity() > 0) {
                quantitiesByVariant.merge(item.getVariant().getId(), item.getQuantity(), OrderService::safeAddQty);
            }
        }
        for (Map.Entry<Long, Integer> entry : quantitiesByVariant.entrySet()) {
            productVariantRepository.findByIdWithLock(entry.getKey()).ifPresent(variant -> {
                variant.setStockQuantity(safeAddQty(variant.getStockQuantity(), entry.getValue()));
                productVariantRepository.save(variant);
            });
        }
    }

    private void validatePaymentStatusTransition(
            PaymentStatus current,
            PaymentStatus target,
            OrderStatus effectiveOrderStatus
    ) {
        if (current == target) {
            return;
        }
        if (current == PaymentStatus.REFUNDED) {
            throw new IllegalStateException("Đơn hàng đã hoàn tiền không thể đổi trạng thái thanh toán");
        }
        if (target == PaymentStatus.REFUNDED) {
            if (current != PaymentStatus.PAID && effectiveOrderStatus != OrderStatus.CANCELLED) {
                throw new IllegalStateException("Chỉ có thể đánh dấu hoàn tiền cho đơn đã thanh toán hoặc đã hủy");
            }
            return;
        }
        if (current == PaymentStatus.PAID && (target == PaymentStatus.PENDING || target == PaymentStatus.FAILED)) {
            throw new IllegalStateException("Không thể chuyển đơn đã thanh toán về trạng thái " + target);
        }
    }

    private OrderStatus parseOrderStatus(String raw) {
        try {
            return OrderStatus.valueOf(raw.trim().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException e) {
            throw new IllegalArgumentException("Trạng thái đơn hàng không hợp lệ: " + raw);
        }
    }

    private PaymentStatus parsePaymentStatus(String raw) {
        try {
            return PaymentStatus.valueOf(raw.trim().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException e) {
            throw new IllegalArgumentException("Trạng thái thanh toán không hợp lệ: " + raw);
        }
    }

    public OrderDTO mapToOrderDTO(Order order) {
        List<OrderItemDTO> itemDTOs = order.getItems().stream().map(item -> OrderItemDTO.builder()
                .id(item.getId())
                .variantId(item.getVariant() != null ? item.getVariant().getId() : null)
                .name(item.getProductName())
                .sku(item.getProductSku())
                .size(item.getVariantSize())
                .color(item.getVariantColor())
                .price(item.getUnitPrice())
                .quantity(item.getQuantity())
                .image(item.getImageUrl())
                .subtotal(item.getSubtotal())
                .build()
        ).collect(Collectors.toList());

        OrderDTO.CustomerDTO customerDTO = OrderDTO.CustomerDTO.builder()
                .fullName(order.getRecipientName())
                .phone(order.getPhoneNumber())
                .email(order.getUser() != null ? order.getUser().getEmail() : "guest@example.com")
                .address(order.getShippingAddress())
                .build();

        return OrderDTO.builder()
                .id(order.getId())
                .orderNumber(order.getOrderNumber())
                .createdAt(order.getCreatedAt())
                .orderStatus(order.getOrderStatus().name().toLowerCase())
                .paymentStatus(order.getPaymentStatus().name().toLowerCase())
                .paymentMethod(order.getPaymentMethod().name())
                .customer(customerDTO)
                .items(itemDTOs)
                .subtotal(order.getSubtotal())
                .shippingFee(order.getShippingFee())
                .discountAmount(order.getDiscountAmount())
                .totalAmount(order.getTotalAmount())
                .trackingNumber(order.getTrackingNumber())
                .estimatedDelivery(order.getEstimatedDelivery())
                .notes(order.getNotes())
                .build();
    }

    private PaymentMethod parsePaymentMethod(String method) {
        if (method == null || method.isBlank()) {
            return PaymentMethod.COD;
        }
        try {
            return PaymentMethod.valueOf(method.trim().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException e) {
            throw new IllegalArgumentException("Phương thức thanh toán không hợp lệ: " + method);
        }
    }

    private String normalizeAndValidateShippingMethod(String shippingMethod) {
        if (shippingMethod == null || shippingMethod.isBlank()) {
            return "standard";
        }
        String normalized = shippingMethod.trim().toLowerCase(Locale.ROOT);
        if (!"standard".equals(normalized) && !"express".equals(normalized)) {
            throw new IllegalArgumentException("Phương thức giao hàng không hợp lệ: " + shippingMethod);
        }
        return normalized;
    }

    private CouponEvaluation evaluateCoupon(String couponCode) {
        if (couponCode == null || couponCode.isBlank()) {
            return new CouponEvaluation(false, false);
        }
        String normalized = couponCode.trim().toUpperCase(Locale.ROOT);
        return switch (normalized) {
            case "ATELIER10", "DISCOUNT10" -> new CouponEvaluation(true, false);
            case "FREESHIP" -> new CouponEvaluation(false, true);
            default -> throw new IllegalArgumentException("Mã khuyến mãi không hợp lệ: " + couponCode.trim());
        };
    }

    private String generateUniqueOrderNumber() {
        String datePart = ORDER_DATE_FMT.format(LocalDate.now());
        for (int attempt = 0; attempt < 15; attempt++) {
            StringBuilder sb = new StringBuilder("ORD-").append(datePart).append('-');
            for (int i = 0; i < 6; i++) {
                sb.append(ORDER_CODE_CHARS.charAt(random.nextInt(ORDER_CODE_CHARS.length())));
            }
            String candidate = sb.toString();
            if (!orderRepository.existsByOrderNumber(candidate)) {
                return candidate;
            }
        }
        return "ORD-" + System.currentTimeMillis() + "-" + (1000 + random.nextInt(9000));
    }

    private String resolvePrimaryImageUrl(Product product) {
        if (product.getProductImages() == null || product.getProductImages().isEmpty()) {
            return "/samples/cloth-1.jpg";
        }
        return product.getProductImages().stream()
                .filter(ProductImage::getIsPrimary)
                .findFirst()
                .map(ProductImage::getImageUrl)
                .orElse(product.getProductImages().get(0).getImageUrl());
    }

    private record CouponEvaluation(boolean percentDiscount, boolean freeStandardShipping) {
    }
}

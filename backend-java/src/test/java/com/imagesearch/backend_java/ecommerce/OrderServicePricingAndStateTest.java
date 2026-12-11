package com.imagesearch.backend_java.ecommerce;

import com.imagesearch.backend_java.auth.common.UserRole;
import com.imagesearch.backend_java.auth.common.UserStatus;
import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.exception.GlobalExceptionHandler;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.ecommerce.controller.AdminOrderController;
import com.imagesearch.backend_java.ecommerce.controller.OrderController;
import com.imagesearch.backend_java.ecommerce.dto.AddToCartRequest;
import com.imagesearch.backend_java.ecommerce.dto.CartDTO;
import com.imagesearch.backend_java.ecommerce.dto.CheckoutRequest;
import com.imagesearch.backend_java.ecommerce.dto.OrderDTO;
import com.imagesearch.backend_java.ecommerce.dto.UpdateInventoryRequest;
import com.imagesearch.backend_java.ecommerce.dto.UpdateOrderStatusRequest;
import com.imagesearch.backend_java.ecommerce.entity.Category;
import com.imagesearch.backend_java.ecommerce.entity.Product;
import com.imagesearch.backend_java.ecommerce.entity.ProductVariant;
import com.imagesearch.backend_java.ecommerce.enums.ProductStatus;
import com.imagesearch.backend_java.ecommerce.repository.CartRepository;
import com.imagesearch.backend_java.ecommerce.repository.CategoryRepository;
import com.imagesearch.backend_java.ecommerce.repository.OrderRepository;
import com.imagesearch.backend_java.ecommerce.repository.ProductRepository;
import com.imagesearch.backend_java.ecommerce.repository.ProductVariantRepository;
import com.imagesearch.backend_java.ecommerce.service.CartService;
import com.imagesearch.backend_java.ecommerce.service.OrderService;
import com.imagesearch.backend_java.ecommerce.service.ProductService;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.data.jpa.test.autoconfigure.DataJpaTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.validation.beanvalidation.LocalValidatorFactoryBean;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@DataJpaTest(properties = {
        "spring.jpa.hibernate.ddl-auto=create-drop",
        "spring.datasource.url=jdbc:h2:mem:ecommerce_test;DB_CLOSE_DELAY=-1;MODE=PostgreSQL"
})
@Import({OrderService.class, CartService.class, ProductService.class})
@Transactional(propagation = Propagation.NOT_SUPPORTED)
class OrderServicePricingAndStateTest {

    @Autowired
    private OrderService orderService;

    @Autowired
    private CartService cartService;

    @Autowired
    private ProductService productService;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private CartRepository cartRepository;

    @Autowired
    private CategoryRepository categoryRepository;

    @Autowired
    private ProductRepository productRepository;

    @Autowired
    private ProductVariantRepository productVariantRepository;

    @Autowired
    private UserRepository userRepository;

    private MockMvc mockMvc;
    private Category testCategory;
    private User buyer;
    private User otherUser;
    private User adminUser;

    @BeforeEach
    void setUp() {
        orderRepository.deleteAll();
        cartRepository.deleteAll();
        productRepository.deleteAll();
        categoryRepository.deleteAll();
        userRepository.deleteAll();

        LocalValidatorFactoryBean validator = new LocalValidatorFactoryBean();
        validator.afterPropertiesSet();
        mockMvc = MockMvcBuilders.standaloneSetup(
                        new OrderController(orderService),
                        new AdminOrderController(orderService)
                )
                .setControllerAdvice(new GlobalExceptionHandler())
                .setValidator(validator)
                .build();

        testCategory = categoryRepository.save(Category.builder()
                .code("upper-" + UUID.randomUUID().toString().substring(0, 6))
                .name("Tops")
                .sortOrder(1)
                .active(true)
                .build());

        buyer = userRepository.save(User.builder()
                .username("buyer")
                .email("buyer@example.com")
                .passwordHash("hash")
                .role(UserRole.USER)
                .status(UserStatus.ACTIVE)
                .build());

        otherUser = userRepository.save(User.builder()
                .username("other")
                .email("other@example.com")
                .passwordHash("hash")
                .role(UserRole.USER)
                .status(UserStatus.ACTIVE)
                .build());

        adminUser = userRepository.save(User.builder()
                .username("admin")
                .email("admin@example.com")
                .passwordHash("hash")
                .role(UserRole.ADMIN)
                .status(UserStatus.ACTIVE)
                .build());
    }

    @Test
    @DisplayName("Server-side pricing enforces coupon discounts, 500k free shipping threshold, express fee, and rejects invalid inputs")
    void serverAuthoritativePricingAndValidation() throws Exception {
        Product product = createProductWithVariant("PRD-PRICE-1", BigDecimal.valueOf(200000), BigDecimal.valueOf(250000), 20, true, ProductStatus.ACTIVE);
        Long variantId = product.getVariants().get(0).getId();

        // Subtotal 200k (< 500k), standard ship = 30k, total = 230k
        OrderDTO standardOrder = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Nguyen A")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .shippingMethod("standard")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(variantId, 1)))
                .build());
        assertThat(standardOrder.getSubtotal()).isEqualByComparingTo("200000");
        assertThat(standardOrder.getShippingFee()).isEqualByComparingTo("30000");
        assertThat(standardOrder.getDiscountAmount()).isEqualByComparingTo("0");
        assertThat(standardOrder.getTotalAmount()).isEqualByComparingTo("230000");

        // Subtotal 400k, DISCOUNT10 = 40k, express = 30k + 20k = 50k, total = 410k
        OrderDTO discountOrder = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Nguyen A")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .shippingMethod("express")
                .couponCode("discount10")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(variantId, 2)))
                .build());
        assertThat(discountOrder.getSubtotal()).isEqualByComparingTo("400000");
        assertThat(discountOrder.getDiscountAmount()).isEqualByComparingTo("40000");
        assertThat(discountOrder.getShippingFee()).isEqualByComparingTo("50000");
        assertThat(discountOrder.getTotalAmount()).isEqualByComparingTo("410000");

        // Subtotal 200k with FREESHIP -> standard ship = 0
        OrderDTO freeShipOrder = orderService.checkout("buyer", CheckoutRequest.CheckoutItemRequest.class != null ? CheckoutRequest.builder()
                .recipientName("Nguyen A")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .shippingMethod("standard")
                .couponCode("FREESHIP")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(variantId, 1)))
                .build() : null);
        assertThat(freeShipOrder.getShippingFee()).isEqualByComparingTo("0");
        assertThat(freeShipOrder.getTotalAmount()).isEqualByComparingTo("200000");

        // Subtotal 600k (>= 500k) with ATELIER10 -> discount = 60k, express = 0 + 20k = 20k
        OrderDTO thresholdExpressOrder = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Nguyen A")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .shippingMethod("express")
                .couponCode("ATELIER10")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(variantId, 3)))
                .build());
        assertThat(thresholdExpressOrder.getSubtotal()).isEqualByComparingTo("600000");
        assertThat(thresholdExpressOrder.getDiscountAmount()).isEqualByComparingTo("60000");
        assertThat(thresholdExpressOrder.getShippingFee()).isEqualByComparingTo("20000");
        assertThat(thresholdExpressOrder.getTotalAmount()).isEqualByComparingTo("560000");

        // Invalid coupon -> 400, invalid shippingMethod -> 400, quantity 0 -> 400
        Authentication buyerAuth = new UsernamePasswordAuthenticationToken("buyer", "N/A");
        mockMvc.perform(post("/orders/checkout")
                        .principal(buyerAuth)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "recipientName": "A",
                                  "phoneNumber": "0900000000",
                                  "shippingAddress": "HN",
                                  "couponCode": "FAKE50",
                                  "items": [{"variantId": %d, "quantity": 1}]
                                }
                                """.formatted(variantId)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error.code").value("BAD_REQUEST"));

        mockMvc.perform(post("/orders/checkout")
                        .principal(buyerAuth)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "recipientName": "A",
                                  "phoneNumber": "0900000000",
                                  "shippingAddress": "HN",
                                  "shippingMethod": "drone",
                                  "items": [{"variantId": %d, "quantity": 1}]
                                }
                                """.formatted(variantId)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error.code").value("BAD_REQUEST"));

        mockMvc.perform(post("/orders/checkout")
                        .principal(buyerAuth)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "recipientName": "A",
                                  "phoneNumber": "0900000000",
                                  "shippingAddress": "HN",
                                  "items": [{"variantId": %d, "quantity": 0}]
                                }
                                """.formatted(variantId)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error.code").value("VALIDATION_ERROR"));
    }

    @Test
    @DisplayName("Duplicate variantIds merge before stock check and inactive variants/products return 409")
    void duplicateVariantsMergeAndInactiveRejected() throws Exception {
        Product activeProduct = createProductWithVariant("PRD-DUP-1", BigDecimal.valueOf(300000), null, 3, true, ProductStatus.ACTIVE);
        Long activeVariantId = activeProduct.getVariants().get(0).getId();

        Product inactiveProduct = createProductWithVariant("PRD-INACT-1", BigDecimal.valueOf(300000), null, 10, true, ProductStatus.INACTIVE);
        Long inactiveProductVariantId = inactiveProduct.getVariants().get(0).getId();

        Authentication buyerAuth = new UsernamePasswordAuthenticationToken("buyer", "N/A");
        // Duplicate lines total 4 > stock 3
        mockMvc.perform(post("/orders/checkout")
                        .principal(buyerAuth)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "recipientName": "A",
                                  "phoneNumber": "0900000000",
                                  "shippingAddress": "HN",
                                  "items": [
                                    {"variantId": %d, "quantity": 2},
                                    {"variantId": %d, "quantity": 2}
                                  ]
                                }
                                """.formatted(activeVariantId, activeVariantId)))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.error.code").value("CONFLICT"));

        assertThat(productVariantRepository.findById(activeVariantId).orElseThrow().getStockQuantity()).isEqualTo(3);

        // Inactive product rejected
        mockMvc.perform(post("/orders/checkout")
                        .principal(buyerAuth)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "recipientName": "A",
                                  "phoneNumber": "0900000000",
                                  "shippingAddress": "HN",
                                  "items": [{"variantId": %d, "quantity": 1}]
                                }
                                """.formatted(inactiveProductVariantId)))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.error.code").value("CONFLICT"));
    }

    @Test
    @DisplayName("Order state machine, customer cancel, stock restoration, and order lookup privacy")
    void orderStateMachineCancelAndAccessControl() throws Exception {
        Product product = createProductWithVariant("PRD-STATE-1", BigDecimal.valueOf(300000), null, 10, true, ProductStatus.ACTIVE);
        Long variantId = product.getVariants().get(0).getId();

        // Add to cart then checkout with clearCart=true
        cartService.addToCart("buyer", AddToCartRequest.builder().variantId(variantId).quantity(2).build());
        OrderDTO order = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Buyer")
                .phoneNumber("0901112223")
                .shippingAddress("HCMC")
                .clearCart(true)
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(variantId, 2)))
                .build());

        assertThat(productVariantRepository.findById(variantId).orElseThrow().getStockQuantity()).isEqualTo(8);
        assertThat(cartService.getCart("buyer").getItems()).isEmpty();

        // Other user cannot view or cancel buyer's order (403)
        Authentication otherAuth = new UsernamePasswordAuthenticationToken("other", "N/A");
        mockMvc.perform(get("/orders/" + order.getOrderNumber()).principal(otherAuth))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.error.code").value("ACCESS_DENIED"));

        mockMvc.perform(post("/orders/" + order.getOrderNumber() + "/cancel").principal(otherAuth))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.error.code").value("ACCESS_DENIED"));

        // Owner cancels PENDING order -> stock restored to 10
        Authentication buyerAuth = new UsernamePasswordAuthenticationToken("buyer", "N/A");
        mockMvc.perform(post("/orders/" + order.getOrderNumber() + "/cancel").principal(buyerAuth))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.orderStatus").value("cancelled"));

        assertThat(productVariantRepository.findById(variantId).orElseThrow().getStockQuantity()).isEqualTo(10);

        // Terminal CANCELLED -> CANCELLED or CANCELLED -> CONFIRMED rejected with 409
        mockMvc.perform(put("/admin/orders/" + order.getId() + "/status")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderStatus\": \"CANCELLED\"}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.error.code").value("CONFLICT"));

        mockMvc.perform(put("/admin/orders/" + order.getId() + "/status")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderStatus\": \"CONFIRMED\"}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.error.code").value("CONFLICT"));

        // Guest order lookup restricted to ADMIN only
        OrderDTO guestOrder = orderService.checkout(null, CheckoutRequest.builder()
                .recipientName("Guest")
                .phoneNumber("0909999999")
                .shippingAddress("Danang")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(variantId, 1)))
                .build());

        mockMvc.perform(get("/orders/" + guestOrder.getOrderNumber()).principal(buyerAuth))
                .andExpect(status().isForbidden());

        Authentication adminAuth = new UsernamePasswordAuthenticationToken("admin", "N/A");
        mockMvc.perform(get("/orders/" + guestOrder.getOrderNumber()).principal(adminAuth))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.orderNumber").value(guestOrder.getOrderNumber()));

        // Valid admin transition PENDING -> CONFIRMED -> SHIPPING -> DELIVERED auto-marks COD PAID
        orderService.updateOrderStatus(guestOrder.getId(), UpdateOrderStatusRequest.builder().orderStatus("CONFIRMED").build());
        // Customer cannot cancel CONFIRMED order
        assertThatThrownBy(() -> orderService.cancelOrderByCustomer("admin", guestOrder.getOrderNumber()))
                .isInstanceOf(IllegalStateException.class);
        orderService.updateOrderStatus(guestOrder.getId(), UpdateOrderStatusRequest.builder().orderStatus("SHIPPING").build());
        OrderDTO delivered = orderService.updateOrderStatus(guestOrder.getId(), UpdateOrderStatusRequest.builder().orderStatus("DELIVERED").build());
        assertThat(delivered.getOrderStatus()).isEqualTo("delivered");
        assertThat(delivered.getPaymentStatus()).isEqualTo("paid");
    }

    @Test
    @DisplayName("Concurrent checkouts prevent overselling and cross-order locking avoids deadlocks")
    void concurrentCheckoutsPreventOversellingAndDeadlocks() throws Exception {
        Product p1 = createProductWithVariant("PRD-CONC-1", BigDecimal.valueOf(300000), null, 5, true, ProductStatus.ACTIVE);
        Product p2 = createProductWithVariant("PRD-CONC-2", BigDecimal.valueOf(300000), null, 5, true, ProductStatus.ACTIVE);
        Long v1 = p1.getVariants().get(0).getId();
        Long v2 = p2.getVariants().get(0).getId();

        int threads = 8;
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        CountDownLatch startGate = new CountDownLatch(1);
        AtomicInteger successCount = new AtomicInteger(0);
        AtomicInteger conflictCount = new AtomicInteger(0);
        List<Future<Void>> futures = new ArrayList<>();

        for (int i = 0; i < threads; i++) {
            final boolean reverseOrder = (i % 2 == 1);
            futures.add(pool.submit((Callable<Void>) () -> {
                startGate.await();
                List<CheckoutRequest.CheckoutItemRequest> items = reverseOrder
                        ? List.of(new CheckoutRequest.CheckoutItemRequest(v2, 2), new CheckoutRequest.CheckoutItemRequest(v1, 2))
                        : List.of(new CheckoutRequest.CheckoutItemRequest(v1, 2), new CheckoutRequest.CheckoutItemRequest(v2, 2));
                try {
                    orderService.checkout("buyer", CheckoutRequest.builder()
                            .recipientName("Concurrent User")
                            .phoneNumber("0901234567")
                            .shippingAddress("Hanoi")
                            .items(items)
                            .build());
                    successCount.incrementAndGet();
                } catch (IllegalStateException ex) {
                    conflictCount.incrementAndGet();
                }
                return null;
            }));
        }

        startGate.countDown();
        for (Future<Void> f : futures) {
            f.get();
        }
        pool.shutdown();

        // Initial stock 5, each checkout needs 2 -> max 2 succeed, 6 rejected, remaining stock 1
        assertThat(successCount.get()).isEqualTo(2);
        assertThat(conflictCount.get()).isEqualTo(6);
        assertThat(productVariantRepository.findById(v1).orElseThrow().getStockQuantity()).isEqualTo(1);
        assertThat(productVariantRepository.findById(v2).orElseThrow().getStockQuantity()).isEqualTo(1);
    }

    @Test
    @DisplayName("Concurrent first-time CartService.addToCart serializes cleanly and getCart stays read-only")
    void concurrentCartAddAndReadOnlyGetCart() throws Exception {
        // Empty cart read does not write in readOnly transaction
        CartDTO initial = cartService.getCart("buyer");
        assertThat(initial.getId()).isNull();
        assertThat(initial.getItems()).isEmpty();

        Product product = createProductWithVariant("PRD-CART-1", BigDecimal.valueOf(250000), null, 20, true, ProductStatus.ACTIVE);
        Long variantId = product.getVariants().get(0).getId();

        int threads = 6;
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        CountDownLatch startGate = new CountDownLatch(1);
        List<Future<Void>> futures = new ArrayList<>();

        for (int i = 0; i < threads; i++) {
            futures.add(pool.submit((Callable<Void>) () -> {
                startGate.await();
                cartService.addToCart("buyer", AddToCartRequest.builder()
                        .variantId(variantId)
                        .quantity(2)
                        .build());
                return null;
            }));
        }

        startGate.countDown();
        for (Future<Void> f : futures) {
            f.get();
        }
        pool.shutdown();

        CartDTO finalCart = cartService.getCart("buyer");
        assertThat(finalCart.getItems()).hasSize(1);
        assertThat(finalCart.getTotalQuantity()).isEqualTo(12);
    }

    @Test
    @DisplayName("Product discountPercent resets to 0 on update when basePrice >= originalPrice and inventory rejects negative delta")
    void productDiscountResetAndInventoryValidation() {
        Product product = createProductWithVariant("PRD-DISC-1", BigDecimal.valueOf(400000), BigDecimal.valueOf(500000), 5, true, ProductStatus.ACTIVE);
        assertThat(product.getDiscountPercent()).isEqualTo(20);

        product.setBasePrice(BigDecimal.valueOf(550000));
        Product updated = productRepository.save(product);
        assertThat(updated.getDiscountPercent()).isEqualTo(0);

        Long variantId = updated.getVariants().get(0).getId();
        assertThatThrownBy(() -> productService.updateInventory(variantId, UpdateInventoryRequest.builder().deltaQuantity(-6).build()))
                .isInstanceOf(IllegalStateException.class);
    }

    private Product createProductWithVariant(
            String sku,
            BigDecimal basePrice,
            BigDecimal originalPrice,
            int stock,
            boolean variantActive,
            ProductStatus status
    ) {
        Product product = Product.builder()
                .category(testCategory)
                .sku(sku)
                .name("Test Product " + sku)
                .basePrice(basePrice)
                .originalPrice(originalPrice)
                .status(status)
                .variants(new ArrayList<>())
                .build();
        product.getVariants().add(ProductVariant.builder()
                .product(product)
                .sku(sku + "-M")
                .size("M")
                .color("Black")
                .colorHex("#111827")
                .stockQuantity(stock)
                .active(variantActive)
                .build());
        return productRepository.save(product);
    }
}

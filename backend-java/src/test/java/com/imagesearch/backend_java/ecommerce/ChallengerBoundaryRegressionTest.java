package com.imagesearch.backend_java.ecommerce;

import com.imagesearch.backend_java.auth.common.UserRole;
import com.imagesearch.backend_java.auth.common.UserStatus;
import com.imagesearch.backend_java.auth.entity.User;
import com.imagesearch.backend_java.auth.exception.GlobalExceptionHandler;
import com.imagesearch.backend_java.auth.mapper.UserMapper;
import com.imagesearch.backend_java.auth.repository.UserRepository;
import com.imagesearch.backend_java.auth.service.AdminUserService;
import com.imagesearch.backend_java.ecommerce.controller.AdminOrderController;
import com.imagesearch.backend_java.ecommerce.controller.OrderController;
import com.imagesearch.backend_java.ecommerce.dto.AddToCartRequest;
import com.imagesearch.backend_java.ecommerce.dto.CartDTO;
import com.imagesearch.backend_java.ecommerce.dto.CheckoutRequest;
import com.imagesearch.backend_java.ecommerce.dto.OrderDTO;
import com.imagesearch.backend_java.ecommerce.dto.UpdateCartItemRequest;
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
import com.imagesearch.backend_java.image.entity.ImageEntity;
import com.imagesearch.backend_java.image.enums.ImageIndexStatus;
import com.imagesearch.backend_java.image.repository.ImageRepository;
import com.imagesearch.backend_java.image.service.MinIOService;
import com.imagesearch.backend_java.index.entity.IndexingJobEntity;
import com.imagesearch.backend_java.index.entity.IndexingJobItemEntity;
import com.imagesearch.backend_java.index.enums.JobStatus;
import com.imagesearch.backend_java.index.enums.JobType;
import com.imagesearch.backend_java.index.repository.IndexingJobItemRepository;
import com.imagesearch.backend_java.index.repository.IndexingJobRepository;
import com.imagesearch.backend_java.index.service.IndexingJobServiceImpl;
import com.imagesearch.backend_java.index.service.IndexingMqPublisher;
import com.imagesearch.backend_java.search.service.QdrantVectorService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.data.jpa.test.autoconfigure.DataJpaTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.validation.beanvalidation.LocalValidatorFactoryBean;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

@DataJpaTest(properties = {
        "spring.jpa.hibernate.ddl-auto=create-drop",
        "spring.datasource.url=jdbc:h2:mem:challenger_boundary_test;DB_CLOSE_DELAY=-1;MODE=PostgreSQL"
})
@Import({OrderService.class, CartService.class, ProductService.class})
@Transactional(propagation = Propagation.NOT_SUPPORTED)
class ChallengerBoundaryRegressionTest {

    @Autowired
    private OrderService orderService;

    @Autowired
    private CartService cartService;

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

    @Autowired
    private ImageRepository imageRepository;

    private MockMvc mockMvc;
    private Category testCategory;
    private User buyer;
    private User otherUser;
    private User adminUser;

    @BeforeEach
    void setUp() {
        SecurityContextHolder.clearContext();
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
                .code("cat-" + UUID.randomUUID().toString().substring(0, 6))
                .name("Outerwear")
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

    @AfterEach
    void tearDown() {
        SecurityContextHolder.clearContext();
    }

    @Test
    @DisplayName("Differential pricing: odd VND rounding, priceOverride, 499999 vs 500000, FREESHIP+express, whitespace/lowercase coupons")
    void differentialPricingBoundaryCases() {
        // Variant with priceOverride = 105 (odd VND ending in 5) -> 10% = 10.5 -> HALF_UP = 11
        Product pOdd = createProduct("PRD-ODD", BigDecimal.valueOf(200000), BigDecimal.valueOf(105), 20, true, ProductStatus.ACTIVE);
        Long vOdd = pOdd.getVariants().get(0).getId();

        OrderDTO oddDiscountOrder = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Buyer")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .shippingMethod("standard")
                .couponCode("  atelier10  ")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(vOdd, 1)))
                .build());
        assertThat(oddDiscountOrder.getSubtotal()).isEqualByComparingTo("105");
        assertThat(oddDiscountOrder.getDiscountAmount()).isEqualByComparingTo("11");
        assertThat(oddDiscountOrder.getShippingFee()).isEqualByComparingTo("30000");
        assertThat(oddDiscountOrder.getTotalAmount()).isEqualByComparingTo("30094");

        // Subtotal == 499999 (< 500000) vs 500000 (>= 500000)
        Product p499k = createProduct("PRD-499", BigDecimal.valueOf(499999), null, 10, true, ProductStatus.ACTIVE);
        Long v499k = p499k.getVariants().get(0).getId();

        OrderDTO belowThreshold = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Buyer")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .shippingMethod("standard")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(v499k, 1)))
                .build());
        assertThat(belowThreshold.getShippingFee()).isEqualByComparingTo("30000");

        OrderDTO freeshipExpressBelow = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Buyer")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .shippingMethod("express")
                .couponCode("  freeship ")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(v499k, 1)))
                .build());
        assertThat(freeshipExpressBelow.getDiscountAmount()).isEqualByComparingTo("0");
        assertThat(freeshipExpressBelow.getShippingFee()).isEqualByComparingTo("20000");
        assertThat(freeshipExpressBelow.getTotalAmount()).isEqualByComparingTo("519999");

        Product p500k = createProduct("PRD-500", BigDecimal.valueOf(500000), null, 10, true, ProductStatus.ACTIVE);
        Long v500k = p500k.getVariants().get(0).getId();

        OrderDTO atThresholdStandard = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Buyer")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .shippingMethod("standard")
                .couponCode("discount10")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(v500k, 1)))
                .build());
        assertThat(atThresholdStandard.getDiscountAmount()).isEqualByComparingTo("50000");
        assertThat(atThresholdStandard.getShippingFee()).isEqualByComparingTo("0");
        assertThat(atThresholdStandard.getTotalAmount()).isEqualByComparingTo("450000");

        OrderDTO atThresholdExpress = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Buyer")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .shippingMethod("express")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(v500k, 1)))
                .build());
        assertThat(atThresholdExpress.getShippingFee()).isEqualByComparingTo("20000");
        assertThat(atThresholdExpress.getTotalAmount()).isEqualByComparingTo("520000");

        // CartDTO uses priceOverride as well
        CartDTO cart = cartService.addToCart("buyer", AddToCartRequest.builder()
                .variantId(vOdd)
                .quantity(2)
                .build());
        assertThat(cart.getSubtotal()).isEqualByComparingTo("210");
    }

    @Test
    @DisplayName("Security boundaries: admin self-block/demote, inactive variant on active product, customer cancel on SHIPPING/DELIVERED")
    void securityAndAuthorizationBoundaries() {
        AdminUserService adminUserService = new AdminUserService(
                userRepository,
                mock(UserMapper.class),
                orderRepository,
                imageRepository
        );
        SecurityContextHolder.getContext().setAuthentication(
                new UsernamePasswordAuthenticationToken("admin", "N/A")
        );

        assertThatThrownBy(() -> adminUserService.updateUserStatus(adminUser.getId(), UserStatus.BLOCKED))
                .isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> adminUserService.updateUserRole(adminUser.getId(), UserRole.USER))
                .isInstanceOf(IllegalStateException.class);

        // Inactive variant on ACTIVE product rejected in CartService and OrderService
        Product activeProdInactiveVar = createProduct("PRD-INACT-VAR", BigDecimal.valueOf(250000), null, 10, false, ProductStatus.ACTIVE);
        Long inactiveVarId = activeProdInactiveVar.getVariants().get(0).getId();

        assertThatThrownBy(() -> cartService.addToCart("buyer", AddToCartRequest.builder()
                .variantId(inactiveVarId)
                .quantity(1)
                .build()))
                .isInstanceOf(IllegalStateException.class);

        assertThatThrownBy(() -> orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Buyer")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(inactiveVarId, 1)))
                .build()))
                .isInstanceOf(IllegalStateException.class);

        // Customer cannot cancel SHIPPING or DELIVERED order
        Product p = createProduct("PRD-SHIP", BigDecimal.valueOf(300000), null, 10, true, ProductStatus.ACTIVE);
        Long vId = p.getVariants().get(0).getId();
        OrderDTO order = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Buyer")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(vId, 1)))
                .build());
        orderService.updateOrderStatus(order.getId(), UpdateOrderStatusRequest.builder().orderStatus("CONFIRMED").build());
        orderService.updateOrderStatus(order.getId(), UpdateOrderStatusRequest.builder().orderStatus("SHIPPING").build());

        assertThatThrownBy(() -> orderService.cancelOrderByCustomer("buyer", order.getOrderNumber()))
                .isInstanceOf(IllegalStateException.class);

        orderService.updateOrderStatus(order.getId(), UpdateOrderStatusRequest.builder().orderStatus("DELIVERED").build());
        assertThatThrownBy(() -> orderService.cancelOrderByCustomer("buyer", order.getOrderNumber()))
                .isInstanceOf(IllegalStateException.class);

        // Other user cannot cancel
        assertThatThrownBy(() -> orderService.cancelOrderByCustomer("other", order.getOrderNumber()))
                .isInstanceOf(SecurityException.class);

        // Cart updateCartItem rejects exceeding stock & deletes when quantity == 0
        CartDTO added = cartService.addToCart("buyer", AddToCartRequest.builder().variantId(vId).quantity(1).build());
        Long cartItemId = added.getItems().get(0).getId();
        assertThatThrownBy(() -> cartService.updateCartItem("buyer", cartItemId, UpdateCartItemRequest.builder().quantity(100).build()))
                .isInstanceOf(IllegalStateException.class);
        CartDTO cleared = cartService.updateCartItem("buyer", cartItemId, UpdateCartItemRequest.builder().quantity(0).build());
        assertThat(cleared.getItems()).isEmpty();
    }

    @Test
    @DisplayName("BUG-1: Duplicate variantId quantities in CheckoutRequest must not overflow 32-bit int to bypass stock or inflate inventory")
    void checkoutRejectsDuplicateVariantQuantityIntegerOverflow() throws Exception {
        Product p = createProduct("PRD-OVF", BigDecimal.valueOf(100000), null, 10, true, ProductStatus.ACTIVE);
        Long variantId = p.getVariants().get(0).getId();

        Authentication buyerAuth = new UsernamePasswordAuthenticationToken("buyer", "N/A");
        // 2_000_000_000 + 2_000_000_000 overflows int to -294_967_296
        mockMvc.perform(post("/orders/checkout")
                        .principal(buyerAuth)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "recipientName": "Attacker",
                                  "phoneNumber": "0900000000",
                                  "shippingAddress": "HN",
                                  "items": [
                                    {"variantId": %d, "quantity": 2000000000},
                                    {"variantId": %d, "quantity": 2000000000}
                                  ]
                                }
                                """.formatted(variantId, variantId)))
                .andExpect(status().is4xxClientError());

        assertThat(productVariantRepository.findById(variantId).orElseThrow().getStockQuantity()).isEqualTo(10);
        assertThat(orderRepository.count()).isZero();
    }

    @Test
    @DisplayName("BUG-1b: CartService.addToCart must not overflow 32-bit int when summing existing + requested quantity")
    void cartAddToCartRejectsQuantityIntegerOverflow() {
        Product p = createProduct("PRD-CART-OVF", BigDecimal.valueOf(100000), null, 10, true, ProductStatus.ACTIVE);
        Long variantId = p.getVariants().get(0).getId();

        cartService.addToCart("buyer", AddToCartRequest.builder()
                .variantId(variantId)
                .quantity(2)
                .build());

        assertThatThrownBy(() -> cartService.addToCart("buyer", AddToCartRequest.builder()
                .variantId(variantId)
                .quantity(Integer.MAX_VALUE)
                .build()))
                .isInstanceOf(RuntimeException.class);

        CartDTO cart = cartService.getCart("buyer");
        assertThat(cart.getItems()).hasSize(1);
        assertThat(cart.getItems().get(0).getQuantity()).isEqualTo(2);
    }

    @Test
    @DisplayName("BUG-2: Concurrent cart-based checkouts (empty items) for same user must not create duplicate orders from one cart")
    void concurrentCartCheckoutDoesNotDuplicateOrders() throws Exception {
        Product p = createProduct("PRD-CART-RACE", BigDecimal.valueOf(200000), null, 10, true, ProductStatus.ACTIVE);
        Long variantId = p.getVariants().get(0).getId();

        cartService.addToCart("buyer", AddToCartRequest.builder()
                .variantId(variantId)
                .quantity(2)
                .build());

        int threads = 4;
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        CountDownLatch startGate = new CountDownLatch(1);
        AtomicInteger successCount = new AtomicInteger(0);
        AtomicInteger errorCount = new AtomicInteger(0);
        List<Future<Void>> futures = new ArrayList<>();

        for (int i = 0; i < threads; i++) {
            futures.add(pool.submit((Callable<Void>) () -> {
                startGate.await();
                try {
                    orderService.checkout("buyer", CheckoutRequest.builder()
                            .recipientName("Buyer")
                            .phoneNumber("0901234567")
                            .shippingAddress("Hanoi")
                            .clearCart(true)
                            .items(List.of())
                            .build());
                    successCount.incrementAndGet();
                } catch (RuntimeException ex) {
                    errorCount.incrementAndGet();
                }
                return null;
            }));
        }

        startGate.countDown();
        for (Future<Void> f : futures) {
            f.get();
        }
        pool.shutdown();

        assertThat(successCount.get()).isEqualTo(1);
        assertThat(errorCount.get()).isEqualTo(threads - 1);
        assertThat(orderRepository.count()).isEqualTo(1);
        assertThat(productVariantRepository.findById(variantId).orElseThrow().getStockQuantity()).isEqualTo(8);
    }

    @Test
    @DisplayName("BUG-3: AdminOrders modal updating trackingNumber with unchanged orderStatus must succeed (not 409 self-transition error)")
    void adminUpdateTrackingNumberWithSameOrderStatusSucceeds() throws Exception {
        Product p = createProduct("PRD-TRK", BigDecimal.valueOf(250000), null, 10, true, ProductStatus.ACTIVE);
        Long variantId = p.getVariants().get(0).getId();
        OrderDTO order = orderService.checkout("buyer", CheckoutRequest.builder()
                .recipientName("Buyer")
                .phoneNumber("0901234567")
                .shippingAddress("Hanoi")
                .items(List.of(new CheckoutRequest.CheckoutItemRequest(variantId, 1)))
                .build());

        mockMvc.perform(put("/admin/orders/" + order.getId() + "/status")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "orderStatus": "PENDING",
                                  "paymentStatus": "PENDING",
                                  "trackingNumber": "GHTK-2026-9999"
                                }
                                """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.trackingNumber").value("GHTK-2026-9999"))
                .andExpect(jsonPath("$.data.orderStatus").value("pending"));
    }

    @Test
    @DisplayName("BUG-4: cancelIndexing must preserve items whose images were already committed INDEXED by backend-ai")
    void cancelIndexingPreservesAlreadyIndexedItems() {
        IndexingJobRepository jobRepo = mock(IndexingJobRepository.class);
        IndexingJobItemRepository itemRepo = mock(IndexingJobItemRepository.class);
        ImageRepository imgRepo = mock(ImageRepository.class);
        IndexingMqPublisher publisher = new IndexingMqPublisher(mock(RabbitTemplate.class));

        IndexingJobServiceImpl service = new IndexingJobServiceImpl(
                jobRepo,
                itemRepo,
                imgRepo,
                userRepository,
                mock(QdrantVectorService.class),
                mock(MinIOService.class),
                publisher
        );
        ReflectionTestUtils.setField(service, "processingTimeoutMinutes", 15L);

        ImageEntity alreadyIndexedImg = ImageEntity.builder().id(1L).indexStatus(ImageIndexStatus.INDEXED).build();
        ImageEntity stillProcessingImg = ImageEntity.builder().id(2L).indexStatus(ImageIndexStatus.PROCESSING).build();

        IndexingJobEntity job = IndexingJobEntity.builder()
                .id(200L)
                .status(JobStatus.RUNNING)
                .jobType(JobType.UPLOAD)
                .totalImages(2)
                .successCount(0)
                .failedCount(0)
                .cancelled(false)
                .build();

        // Simulate stale item1 status (PROCESSING) while backend-ai already updated image 1 to INDEXED
        IndexingJobItemEntity item1 = IndexingJobItemEntity.builder()
                .id(21L)
                .indexingJob(job)
                .image(alreadyIndexedImg)
                .status(ImageIndexStatus.PROCESSING)
                .build();
        IndexingJobItemEntity item2 = IndexingJobItemEntity.builder()
                .id(22L)
                .indexingJob(job)
                .image(stillProcessingImg)
                .status(ImageIndexStatus.PROCESSING)
                .build();

        when(jobRepo.findById(200L)).thenReturn(Optional.of(job));
        when(itemRepo.findByIndexingJobId(200L)).thenReturn(List.of(item1, item2));

        service.cancelIndexing(200L);

        assertThat(job.getStatus()).isEqualTo(JobStatus.CANCELLED);
        assertThat(item1.getStatus()).isEqualTo(ImageIndexStatus.INDEXED);
        assertThat(item2.getStatus()).isEqualTo(ImageIndexStatus.FAILED);
        assertThat(job.getSuccessCount()).isEqualTo(1);
        assertThat(job.getFailedCount()).isEqualTo(1);
    }

    private Product createProduct(
            String sku,
            BigDecimal basePrice,
            BigDecimal priceOverride,
            int stock,
            boolean variantActive,
            ProductStatus status
    ) {
        Product product = Product.builder()
                .category(testCategory)
                .sku(sku)
                .name("Test Product " + sku)
                .basePrice(basePrice)
                .originalPrice(basePrice)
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
                .priceOverride(priceOverride)
                .active(variantActive)
                .build());
        return productRepository.save(product);
    }
}

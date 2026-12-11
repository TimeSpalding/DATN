import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { useAuth } from './AuthContext';
import { cartService } from '../services/cartService';

const CartContext = createContext();

const CART_STORAGE_KEY = 'latelier_shopping_cart';
const COUPON_STORAGE_KEY = 'latelier_applied_coupon';
const FREE_SHIPPING_THRESHOLD = 500000;
const STANDARD_SHIPPING_FEE = 30000;
const EXPRESS_SURCHARGE = 20000;

// Giữ promise đồng bộ theo token để tránh gọi trùng lặp khi React StrictMode mount 2 lần
const inflightAuthSyncMap = new Map();

const readGuestCart = () => {
  try {
    const saved = localStorage.getItem(CART_STORAGE_KEY);
    const parsed = saved ? JSON.parse(saved) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
};

const readAppliedCoupon = () => {
  try {
    const saved = localStorage.getItem(COUPON_STORAGE_KEY);
    return saved ? JSON.parse(saved) : null;
  } catch {
    return null;
  }
};

const mapServerCartItem = (dto) => {
  const unitPrice = Number(dto?.price ?? 0);
  return {
    id: dto.id,
    cartItemId: dto.id,
    productId: dto.productId,
    variantId: dto.variantId,
    sku: dto.sku,
    name: dto.productName,
    size: dto.size,
    color: dto.color,
    colorHex: dto.colorHex,
    rawPrice: unitPrice,
    image: dto.image,
    quantity: Math.max(1, Number(dto.quantity) || 1),
    stockQuantity: dto.stockQuantity ?? null,
    inStock: dto.inStock !== false,
    product: {
      id: dto.productId,
      name: dto.productName,
      rawPrice: unitPrice,
      image: dto.image,
    },
  };
};

const normalizeVariantCandidates = (product) => {
  if (Array.isArray(product?.variants) && product.variants.length > 0) {
    return product.variants.map((v) => ({
      variantId: v.id ?? v.variantId ?? null,
      size: v.size ?? null,
      color: v.color ?? null,
      colorHex: v.colorHex ?? null,
      stockQuantity: Number(v.stockQuantity ?? v.stock ?? 0),
      priceOverride: v.priceOverride != null ? Number(v.priceOverride) : null,
      active: v.active !== false,
    }));
  }

  if (Array.isArray(product?.sizes) && product.sizes.length > 0) {
    return product.sizes.map((s) => ({
      variantId: s.variantId ?? s.id ?? null,
      size: s.size ?? null,
      color: s.color ?? null,
      colorHex: s.colorHex ?? null,
      stockQuantity: Number(s.stockQuantity ?? s.stock ?? 0),
      priceOverride: s.priceOverride != null ? Number(s.priceOverride) : null,
      active: s.active !== false,
    }));
  }

  return [];
};

const resolveProductVariant = (product, requestedSize, requestedColor) => {
  const candidates = normalizeVariantCandidates(product);
  if (candidates.length === 0) {
    return { error: 'Sản phẩm này hiện chưa có biến thể hợp lệ để thêm vào giỏ hàng.' };
  }

  const normalizedColor = requestedColor ? String(requestedColor).trim().toLowerCase() : null;

  // Khi người gọi không chỉ định size (ví dụ thêm nhanh từ card), chọn biến thể còn hàng đầu tiên
  if (requestedSize === null || requestedSize === undefined || String(requestedSize).trim() === '') {
    const validCandidates = candidates.filter((c) => c.variantId != null && c.active);
    const inStockByColor = normalizedColor
      ? validCandidates.find(
          (c) => c.stockQuantity > 0 && c.color && c.color.trim().toLowerCase() === normalizedColor
        )
      : null;
    const firstInStock = inStockByColor || validCandidates.find((c) => c.stockQuantity > 0);
    if (!firstInStock) {
      return { error: 'Sản phẩm hiện đã hết hàng.' };
    }
    const unitPrice =
      firstInStock.priceOverride != null ? firstInStock.priceOverride : Number(product.rawPrice ?? 0);
    return { variant: { ...firstInStock, unitPrice } };
  }

  const normalizedSize = String(requestedSize).trim().toUpperCase();
  const sizeMatches = candidates.filter(
    (c) => String(c.size || '').trim().toUpperCase() === normalizedSize
  );

  if (sizeMatches.length === 0) {
    return { error: `Không tìm thấy phiên bản kích cỡ ${requestedSize} cho sản phẩm này.` };
  }

  let matched = null;
  if (normalizedColor) {
    const colorKnownInSize = sizeMatches.some((c) => Boolean(c.color));
    if (colorKnownInSize) {
      matched =
        sizeMatches.find(
          (c) =>
            c.active &&
            c.stockQuantity > 0 &&
            c.color &&
            c.color.trim().toLowerCase() === normalizedColor
        ) ||
        sizeMatches.find(
          (c) => c.color && c.color.trim().toLowerCase() === normalizedColor
        );
      if (!matched) {
        return { error: `Phiên bản size ${requestedSize} màu ${requestedColor} hiện không có sẵn.` };
      }
    }
  }

  if (!matched) {
    matched =
      sizeMatches.find((c) => c.active && c.stockQuantity > 0) ||
      sizeMatches[0];
  }

  if (!matched || matched.variantId == null) {
    return { error: 'Không xác định được mã biến thể sản phẩm hợp lệ.' };
  }

  if (!matched.active || matched.stockQuantity <= 0) {
    return { error: `Sản phẩm phiên bản ${matched.size} hiện đã hết hàng.` };
  }

  const unitPrice =
    matched.priceOverride != null ? matched.priceOverride : Number(product.rawPrice ?? 0);

  return { variant: { ...matched, unitPrice } };
};

const syncGuestAndServerCart = async (tokenKey) => {
  if (inflightAuthSyncMap.has(tokenKey)) {
    return inflightAuthSyncMap.get(tokenKey);
  }

  const syncPromise = (async () => {
    const guestItems = readGuestCart();
    const mergeWarnings = [];

    if (guestItems.length > 0) {
      for (const item of guestItems) {
        const parsedVariantId = Number(item.variantId);
        if (!item.variantId || Number.isNaN(parsedVariantId) || parsedVariantId <= 0) {
          continue;
        }
        try {
          await cartService.addToCart({
            variantId: parsedVariantId,
            productId: item.productId,
            size: item.size,
            color: item.color,
            quantity: Math.max(1, Number(item.quantity) || 1),
          });
        } catch (err) {
          mergeWarnings.push(err?.message || 'Một số sản phẩm trong giỏ tạm không còn đủ hàng.');
        }
      }
      localStorage.removeItem(CART_STORAGE_KEY);
    }

    const serverCart = await cartService.getCart();
    const mappedItems = Array.isArray(serverCart?.items)
      ? serverCart.items.map(mapServerCartItem)
      : [];

    return { items: mappedItems, warnings: mergeWarnings };
  })().finally(() => {
    inflightAuthSyncMap.delete(tokenKey);
  });

  inflightAuthSyncMap.set(tokenKey, syncPromise);
  return syncPromise;
};

export const CartProvider = ({ children }) => {
  const { isAuthenticated, accessToken } = useAuth();
  const [cartItems, setCartItems] = useState(() => (isAuthenticated ? [] : readGuestCart()));
  const [appliedCoupon, setAppliedCoupon] = useState(readAppliedCoupon);
  const [isCartOpen, setIsCartOpen] = useState(false);
  const [isSyncingCart, setIsSyncingCart] = useState(false);
  const [toastNotification, setToastNotification] = useState(null);

  const prevAuthenticatedRef = useRef(isAuthenticated);

  const showToast = useCallback((message, type = 'success') => {
    setToastNotification({ message, type, id: Date.now() });
  }, []);

  // Lưu giỏ hàng khách (chưa đăng nhập) vào localStorage
  useEffect(() => {
    if (isAuthenticated) return;
    try {
      localStorage.setItem(CART_STORAGE_KEY, JSON.stringify(cartItems));
    } catch (e) {
      console.error('Failed to save cart to localStorage', e);
    }
  }, [cartItems, isAuthenticated]);

  // Đồng bộ giỏ hàng với backend khi đăng nhập hoặc chuyển trạng thái đăng xuất
  useEffect(() => {
    let active = true;
    const wasAuthenticated = prevAuthenticatedRef.current;
    prevAuthenticatedRef.current = isAuthenticated;

    if (!isAuthenticated) {
      if (wasAuthenticated) {
        localStorage.removeItem(CART_STORAGE_KEY);
        queueMicrotask(() => {
          if (active) {
            setCartItems([]);
          }
        });
      }
      return () => {
        active = false;
      };
    }

    const tokenKey = accessToken || 'authenticated';
    queueMicrotask(() => {
      if (active) {
        setIsSyncingCart(true);
      }
    });

    syncGuestAndServerCart(tokenKey)
      .then(({ items, warnings }) => {
        if (!active) return;
        setCartItems(items);
        if (warnings.length > 0) {
          showToast(warnings[0], 'info');
        }
      })
      .catch((err) => {
        if (!active) return;
        console.error('Failed to sync cart with server:', err);
      })
      .finally(() => {
        if (active) {
          setIsSyncingCart(false);
        }
      });

    return () => {
      active = false;
    };
  }, [isAuthenticated, accessToken, showToast]);

  useEffect(() => {
    if (!toastNotification) return undefined;
    const timer = setTimeout(() => {
      setToastNotification(null);
    }, 3500);
    return () => clearTimeout(timer);
  }, [toastNotification]);

  const refreshCart = useCallback(async () => {
    if (!isAuthenticated) {
      setCartItems(readGuestCart());
      return;
    }
    const serverCart = await cartService.getCart();
    setCartItems(Array.isArray(serverCart?.items) ? serverCart.items.map(mapServerCartItem) : []);
  }, [isAuthenticated]);

  const addToCart = useCallback(
    async (product, size = null, color = null, quantity = 1, openDrawer = true) => {
      if (!product) return false;

      const qty = Math.max(1, Number(quantity) || 1);
      const { variant, error } = resolveProductVariant(product, size, color);
      if (error || !variant) {
        showToast(error || 'Không thể thêm sản phẩm vào giỏ hàng.', 'error');
        return false;
      }

      const existingItem = cartItems.find(
        (item) => Number(item.variantId) === Number(variant.variantId)
      );
      const currentQty = existingItem ? existingItem.quantity : 0;

      if (variant.stockQuantity != null && currentQty + qty > variant.stockQuantity) {
        showToast(
          `Số lượng vượt quá tồn kho (chỉ còn ${variant.stockQuantity} sản phẩm cho phiên bản này).`,
          'error'
        );
        return false;
      }

      const resolvedColor = variant.color || color || product.colors?.[0]?.name || 'Tiêu chuẩn';

      if (isAuthenticated) {
        try {
          const serverCart = await cartService.addToCart({
            variantId: variant.variantId,
            productId: product.id,
            size: variant.size,
            color: resolvedColor,
            quantity: qty,
          });
          setCartItems(
            Array.isArray(serverCart?.items) ? serverCart.items.map(mapServerCartItem) : []
          );
        } catch (err) {
          showToast(err?.message || 'Không thể thêm sản phẩm vào giỏ hàng.', 'error');
          return false;
        }
      } else {
        const itemUniqueId = `${product.id}-${variant.variantId}`;
        setCartItems((prev) => {
          const existingIndex = prev.findIndex(
            (item) => Number(item.variantId) === Number(variant.variantId) || item.id === itemUniqueId
          );
          if (existingIndex > -1) {
            const updated = [...prev];
            updated[existingIndex] = {
              ...updated[existingIndex],
              quantity: updated[existingIndex].quantity + qty,
              rawPrice: variant.unitPrice,
              stockQuantity: variant.stockQuantity,
              product: {
                ...updated[existingIndex].product,
                rawPrice: variant.unitPrice,
              },
            };
            return updated;
          }
          return [
            ...prev,
            {
              id: itemUniqueId,
              productId: product.id,
              variantId: variant.variantId,
              sku: product.sku,
              name: product.name,
              size: variant.size,
              color: resolvedColor,
              colorHex: variant.colorHex || null,
              rawPrice: variant.unitPrice,
              image: product.image,
              quantity: qty,
              stockQuantity: variant.stockQuantity,
              product: {
                id: product.id,
                name: product.name,
                rawPrice: variant.unitPrice,
                image: product.image,
              },
              addedAt: Date.now(),
            },
          ];
        });
      }

      showToast(`Đã thêm "${product.name}" vào giỏ hàng!`);
      if (openDrawer) {
        setIsCartOpen(true);
      }
      return true;
    },
    [cartItems, isAuthenticated, showToast]
  );

  const removeFromCart = useCallback(
    async (cartItemId) => {
      if (isAuthenticated) {
        try {
          const serverCart = await cartService.removeCartItem(cartItemId);
          setCartItems(
            Array.isArray(serverCart?.items) ? serverCart.items.map(mapServerCartItem) : []
          );
          showToast('Đã xóa sản phẩm khỏi giỏ hàng', 'info');
        } catch (err) {
          showToast(err?.message || 'Không thể xóa sản phẩm khỏi giỏ hàng.', 'error');
        }
        return;
      }

      setCartItems((prev) =>
        prev.filter((item) => item.id !== cartItemId && item.cartItemId !== cartItemId)
      );
      showToast('Đã xóa sản phẩm khỏi giỏ hàng', 'info');
    },
    [isAuthenticated, showToast]
  );

  const updateQuantity = useCallback(
    async (cartItemId, newQty) => {
      const parsedQty = Number(newQty);
      if (Number.isNaN(parsedQty) || parsedQty <= 0) {
        await removeFromCart(cartItemId);
        return;
      }

      const targetItem = cartItems.find(
        (item) => item.id === cartItemId || item.cartItemId === cartItemId
      );
      let clampedQty = parsedQty;
      if (targetItem?.stockQuantity != null && parsedQty > targetItem.stockQuantity) {
        clampedQty = Math.max(1, targetItem.stockQuantity);
        showToast(`Chỉ còn ${targetItem.stockQuantity} sản phẩm trong kho.`, 'error');
        if (targetItem.quantity === clampedQty) {
          return;
        }
      }

      if (isAuthenticated) {
        try {
          const serverCart = await cartService.updateCartItem(cartItemId, clampedQty);
          setCartItems(
            Array.isArray(serverCart?.items) ? serverCart.items.map(mapServerCartItem) : []
          );
        } catch (err) {
          showToast(err?.message || 'Không thể cập nhật số lượng sản phẩm.', 'error');
        }
        return;
      }

      setCartItems((prev) =>
        prev.map((item) =>
          item.id === cartItemId || item.cartItemId === cartItemId
            ? { ...item, quantity: clampedQty }
            : item
        )
      );
    },
    [cartItems, isAuthenticated, removeFromCart, showToast]
  );

  const clearCart = useCallback(
    async (options) => {
      const skipServerSync =
        options && typeof options === 'object' && 'skipServerSync' in options
          ? Boolean(options.skipServerSync)
          : false;

      if (isAuthenticated && !skipServerSync) {
        try {
          await cartService.clearCart();
        } catch (err) {
          showToast(err?.message || 'Không thể làm trống giỏ hàng trên máy chủ.', 'error');
        }
      }

      setCartItems([]);
      setAppliedCoupon(null);
      localStorage.removeItem(CART_STORAGE_KEY);
      localStorage.removeItem(COUPON_STORAGE_KEY);
    },
    [isAuthenticated, showToast]
  );

  const applyCoupon = useCallback(
    (code) => {
      const cleanCode = (code || '').trim().toUpperCase();
      if (cleanCode === 'ATELIER10' || cleanCode === 'DISCOUNT10') {
        const coupon = {
          code: cleanCode,
          discountPercent: 10,
          freeShipping: false,
          description: 'Giảm 10% tổng đơn hàng',
        };
        setAppliedCoupon(coupon);
        localStorage.setItem(COUPON_STORAGE_KEY, JSON.stringify(coupon));
        showToast('Áp dụng mã giảm giá 10% thành công!');
        return { success: true, message: 'Áp dụng mã thành công', coupon };
      }

      if (cleanCode === 'FREESHIP') {
        const coupon = {
          code: cleanCode,
          discountPercent: 0,
          freeShipping: true,
          description: 'Miễn phí vận chuyển toàn quốc',
        };
        setAppliedCoupon(coupon);
        localStorage.setItem(COUPON_STORAGE_KEY, JSON.stringify(coupon));
        showToast('Áp dụng mã miễn phí vận chuyển!');
        return { success: true, message: 'Áp dụng mã thành công', coupon };
      }

      showToast('Mã khuyến mãi không hợp lệ hoặc đã hết hạn', 'error');
      return { success: false, message: 'Mã khuyến mãi không hợp lệ' };
    },
    [showToast]
  );

  const removeCoupon = useCallback(() => {
    setAppliedCoupon(null);
    localStorage.removeItem(COUPON_STORAGE_KEY);
    showToast('Đã hủy áp dụng mã giảm giá', 'info');
  }, [showToast]);

  const totalItemsCount = cartItems.reduce((acc, item) => acc + (Number(item.quantity) || 0), 0);

  const subtotal = cartItems.reduce((acc, item) => {
    const unitPrice = Number(item.rawPrice ?? item.product?.rawPrice ?? 0);
    return acc + unitPrice * (Number(item.quantity) || 0);
  }, 0);

  const isFreeShipping = subtotal >= FREE_SHIPPING_THRESHOLD || Boolean(appliedCoupon?.freeShipping);
  const baseShippingFee = cartItems.length === 0 ? 0 : isFreeShipping ? 0 : STANDARD_SHIPPING_FEE;
  const shippingFee = baseShippingFee;
  const expressShippingFee = cartItems.length === 0 ? 0 : baseShippingFee + EXPRESS_SURCHARGE;

  const getShippingFee = useCallback(
    (shippingMethod = 'standard') => {
      if (cartItems.length === 0) return 0;
      return shippingMethod === 'express' ? baseShippingFee + EXPRESS_SURCHARGE : baseShippingFee;
    },
    [cartItems.length, baseShippingFee]
  );

  const discountAmount = appliedCoupon?.discountPercent
    ? Math.round((subtotal * appliedCoupon.discountPercent) / 100)
    : 0;

  const totalAmount = Math.max(0, subtotal - discountAmount + shippingFee);

  return (
    <CartContext.Provider
      value={{
        cartItems,
        totalItemsCount,
        subtotal,
        shippingFee,
        expressShippingFee,
        getShippingFee,
        discountAmount,
        totalAmount,
        FREE_SHIPPING_THRESHOLD,
        isFreeShipping,
        appliedCoupon,
        isCartOpen,
        isSyncingCart,
        toastNotification,
        setIsCartOpen,
        openCart: () => setIsCartOpen(true),
        closeCart: () => setIsCartOpen(false),
        addToCart,
        removeFromCart,
        updateQuantity,
        clearCart,
        refreshCart,
        applyCoupon,
        removeCoupon,
        showToast,
      }}
    >
      {children}
    </CartContext.Provider>
  );
};

// eslint-disable-next-line react-refresh/only-export-components
export const useCart = () => {
  const context = useContext(CartContext);
  if (!context) {
    throw new Error('useCart must be used within a CartProvider');
  }
  return context;
};

import apiClient, { extractApiErrorMessage } from './apiClient';

const ORDER_RECEIPT_STORAGE_PREFIX = 'latelier_order_receipt_';
const USE_MOCK_ORDERS = import.meta.env.VITE_USE_MOCK_SEARCH_RESULTS === 'true';

const isAbortError = (error, signal) =>
  Boolean(signal?.aborted) || error?.name === 'AbortError' || error?.code === 'ERR_CANCELED';

export const saveOrderReceipt = (orderData) => {
  if (!orderData?.orderNumber) return;
  try {
    sessionStorage.setItem(
      `${ORDER_RECEIPT_STORAGE_PREFIX}${orderData.orderNumber}`,
      JSON.stringify(orderData)
    );
  } catch (err) {
    console.warn('Could not save order receipt to sessionStorage:', err?.message);
  }
};

export const getOrderReceipt = (orderNumber) => {
  if (!orderNumber) return null;
  try {
    const raw = sessionStorage.getItem(`${ORDER_RECEIPT_STORAGE_PREFIX}${orderNumber}`);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
};

const formatShippingAddress = (customer) => {
  const parts = [customer?.address, customer?.district, customer?.city]
    .map((part) => (typeof part === 'string' ? part.trim() : ''))
    .filter(Boolean);
  return parts.join(', ');
};

export const orderService = {
  getOrderReceipt,

  createOrder: async ({
    customer,
    items,
    shippingMethod = 'standard',
    paymentMethod = 'COD',
    couponCode = null,
    clearCart = true,
    notes = '',
  }) => {
    const hasItems = Array.isArray(items) && items.length > 0;
    const mappedItems = hasItems
      ? items.map((item) => {
          const parsedVariantId = Number(item.variantId);
          if (!item.variantId || Number.isNaN(parsedVariantId) || parsedVariantId <= 0) {
            throw new Error(
              `Sản phẩm "${item.product?.name || item.name || ''}" chưa có mã biến thể hợp lệ.`
            );
          }
          return {
            variantId: parsedVariantId,
            quantity: Math.max(1, Number(item.quantity) || 1),
          };
        })
      : [];

    const normalizedCoupon =
      typeof couponCode === 'string' && couponCode.trim()
        ? couponCode.trim().toUpperCase()
        : null;

    const payload = {
      recipientName: customer?.fullName?.trim() || '',
      phoneNumber: customer?.phone?.trim() || '',
      shippingAddress: formatShippingAddress(customer),
      shippingMethod: shippingMethod || 'standard',
      paymentMethod: paymentMethod || 'COD',
      couponCode: normalizedCoupon,
      clearCart: Boolean(clearCart),
      notes: notes || '',
      items: mappedItems,
    };

    try {
      const res = await apiClient.post('/orders/checkout', payload);
      if (res.data && res.data.success && res.data.data) {
        const orderData = res.data.data;
        saveOrderReceipt(orderData);
        return { success: true, data: orderData };
      }
      throw new Error(res.data?.error?.message || 'Không thể khởi tạo đơn hàng.');
    } catch (err) {
      if (USE_MOCK_ORDERS) {
        const orderNumber = `ORD-${Math.floor(100000 + Math.random() * 900000)}`;
        const mockOrder = {
          id: orderNumber,
          orderNumber,
          createdAt: new Date().toISOString(),
          orderStatus: 'pending',
          paymentStatus: 'pending',
          paymentMethod,
          customer,
          items,
          shippingMethod,
          notes,
        };
        saveOrderReceipt(mockOrder);
        return { success: true, data: mockOrder };
      }
      throw new Error(extractApiErrorMessage(err, 'Không thể tạo đơn hàng. Vui lòng thử lại.'), {
        cause: err,
      });
    }
  },

  getOrders: async ({ page = 0, size = 20, signal } = {}) => {
    try {
      const res = await apiClient.get('/orders/my-orders', {
        params: { page, size },
        signal,
      });
      if (res.data && res.data.success && res.data.data) {
        const pageData = res.data.data;
        return {
          success: true,
          data: pageData.content || [],
          pagination: {
            page: pageData.page ?? page,
            size: pageData.size ?? size,
            totalElements: pageData.totalElements ?? 0,
            totalPages: pageData.totalPages ?? 1,
          },
        };
      }
      throw new Error(res.data?.error?.message || 'Không thể tải danh sách đơn hàng.');
    } catch (err) {
      if (isAbortError(err, signal)) {
        throw err;
      }
      throw new Error(extractApiErrorMessage(err, 'Không thể tải danh sách đơn hàng.'), {
        cause: err,
      });
    }
  },

  getAllOrdersAdmin: async ({ page = 0, size = 20, status, signal } = {}) => {
    try {
      const res = await apiClient.get('/admin/orders', {
        params: {
          page,
          size,
          ...(status && status !== 'ALL' ? { status } : {}),
        },
        signal,
      });
      if (res.data && res.data.success && res.data.data) {
        const pageData = res.data.data;
        return {
          success: true,
          data: pageData.content || [],
          pagination: {
            page: pageData.page ?? page,
            size: pageData.size ?? size,
            totalElements: pageData.totalElements ?? 0,
            totalPages: pageData.totalPages ?? 1,
          },
        };
      }
      throw new Error(res.data?.error?.message || 'Không thể tải danh sách đơn hàng quản trị.');
    } catch (err) {
      if (isAbortError(err, signal)) {
        throw err;
      }
      throw new Error(extractApiErrorMessage(err, 'Không thể tải danh sách đơn hàng quản trị.'), {
        cause: err,
      });
    }
  },

  getOrderById: async (orderNumberOrId, { signal } = {}) => {
    try {
      const res = await apiClient.get(`/orders/${encodeURIComponent(orderNumberOrId)}`, { signal });
      if (res.data && res.data.success && res.data.data) {
        return {
          success: true,
          data: res.data.data,
        };
      }
      throw new Error(res.data?.error?.message || `Không tìm thấy đơn hàng ${orderNumberOrId}.`);
    } catch (err) {
      if (isAbortError(err, signal)) {
        throw err;
      }
      throw new Error(extractApiErrorMessage(err, `Không tìm thấy đơn hàng ${orderNumberOrId}.`), {
        cause: err,
      });
    }
  },

  updateOrderStatus: async (orderId, statusOrPayload) => {
    const payload =
      typeof statusOrPayload === 'string'
        ? { orderStatus: statusOrPayload.toUpperCase() }
        : {
            ...(statusOrPayload?.orderStatus
              ? { orderStatus: String(statusOrPayload.orderStatus).toUpperCase() }
              : {}),
            ...(statusOrPayload?.paymentStatus
              ? { paymentStatus: String(statusOrPayload.paymentStatus).toUpperCase() }
              : {}),
            ...(statusOrPayload?.trackingNumber !== undefined
              ? { trackingNumber: statusOrPayload.trackingNumber }
              : {}),
          };

    try {
      const res = await apiClient.put(`/admin/orders/${encodeURIComponent(orderId)}/status`, payload);
      if (res.data && res.data.success && res.data.data) {
        return { success: true, data: res.data.data };
      }
      throw new Error(res.data?.error?.message || 'Không thể cập nhật trạng thái đơn hàng.');
    } catch (err) {
      throw new Error(extractApiErrorMessage(err, 'Không thể cập nhật trạng thái đơn hàng.'), {
        cause: err,
      });
    }
  },

  cancelOrder: async (orderNumber) => {
    if (!orderNumber) {
      throw new Error('Không tìm thấy mã đơn hàng để hủy.');
    }
    try {
      const res = await apiClient.post(`/orders/${encodeURIComponent(orderNumber)}/cancel`);
      if (res.data && res.data.success && res.data.data) {
        return { success: true, data: res.data.data };
      }
      throw new Error(res.data?.error?.message || 'Không thể hủy đơn hàng này.');
    } catch (err) {
      throw new Error(extractApiErrorMessage(err, 'Không thể hủy đơn hàng này.'), {
        cause: err,
      });
    }
  },
};

import apiClient, { extractApiErrorMessage } from './apiClient';

const unwrapCartData = (response) => response?.data?.data ?? response?.data;

export const cartService = {
  getCart: async ({ signal } = {}) => {
    try {
      const response = await apiClient.get('/cart', { signal });
      return unwrapCartData(response);
    } catch (error) {
      if (error?.name === 'AbortError' || error?.code === 'ERR_CANCELED') {
        throw error;
      }
      throw new Error(extractApiErrorMessage(error, 'Không thể tải giỏ hàng.'), { cause: error });
    }
  },

  addToCart: async ({ variantId, productId, size, color, quantity = 1 } = {}) => {
    try {
      const payload = {
        variantId: variantId ?? null,
        productId: productId ?? null,
        size: size ?? null,
        color: color ?? null,
        quantity: Math.max(1, Number(quantity) || 1),
      };
      const response = await apiClient.post('/cart/items', payload);
      return unwrapCartData(response);
    } catch (error) {
      throw new Error(extractApiErrorMessage(error, 'Không thể thêm sản phẩm vào giỏ hàng.'), { cause: error });
    }
  },

  updateCartItem: async (itemId, quantity) => {
    try {
      const response = await apiClient.put(`/cart/items/${encodeURIComponent(itemId)}`, {
        quantity: Number(quantity),
      });
      return unwrapCartData(response);
    } catch (error) {
      throw new Error(extractApiErrorMessage(error, 'Không thể cập nhật số lượng sản phẩm.'), { cause: error });
    }
  },

  removeCartItem: async (itemId) => {
    try {
      const response = await apiClient.delete(`/cart/items/${encodeURIComponent(itemId)}`);
      return unwrapCartData(response);
    } catch (error) {
      throw new Error(extractApiErrorMessage(error, 'Không thể xóa sản phẩm khỏi giỏ hàng.'), { cause: error });
    }
  },

  clearCart: async () => {
    try {
      const response = await apiClient.delete('/cart');
      return unwrapCartData(response);
    } catch (error) {
      throw new Error(extractApiErrorMessage(error, 'Không thể làm trống giỏ hàng.'), { cause: error });
    }
  },
};

export default cartService;

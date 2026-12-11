import apiClient, { extractApiErrorMessage } from './apiClient';
import { CATALOG_PRODUCTS } from '../mocks/catalogData';

const LOCAL_STORAGE_CUSTOM_PRODUCTS = 'latelier_custom_products';
const USE_MOCK_CATALOG = import.meta.env.VITE_USE_MOCK_SEARCH_RESULTS === 'true';

const isAbortError = (error, signal) =>
  Boolean(signal?.aborted) || error?.name === 'AbortError' || error?.code === 'ERR_CANCELED';

const getMergedMockProducts = () => {
  try {
    const custom = JSON.parse(localStorage.getItem(LOCAL_STORAGE_CUSTOM_PRODUCTS) || '[]');
    return [...custom, ...CATALOG_PRODUCTS];
  } catch {
    return CATALOG_PRODUCTS;
  }
};

const normalizePageResult = (pageData, fallbackLimit) => ({
  success: true,
  data: pageData?.content || [],
  pagination: {
    page: (pageData?.page || 0) + 1,
    limit: pageData?.size || fallbackLimit,
    total: pageData?.totalElements || 0,
    totalPages: pageData?.totalPages || 1,
  },
});

export const catalogService = {
  getProducts: async ({
    category = 'all',
    search = '',
    sort = 'popular',
    minPrice = 0,
    maxPrice = 5000000,
    size = 'all',
    gender = 'all',
    page = 1,
    limit = 12,
    signal,
  } = {}) => {
    if (!USE_MOCK_CATALOG) {
      try {
        const response = await apiClient.get('/products', {
          params: {
            category,
            search: search || undefined,
            sort,
            minPrice: minPrice > 0 ? minPrice : undefined,
            maxPrice: maxPrice < 5000000 ? maxPrice : undefined,
            size,
            gender,
            page,
            limit,
          },
          signal,
        });
        if (response.data && response.data.success && response.data.data) {
          return normalizePageResult(response.data.data, limit);
        }
        throw new Error(response.data?.error?.message || 'Không thể tải danh sách sản phẩm.');
      } catch (err) {
        if (isAbortError(err, signal)) {
          throw err;
        }
        throw new Error(extractApiErrorMessage(err, 'Không thể tải danh sách sản phẩm.'), { cause: err });
      }
    }

    // Chế độ mock offline khi bật VITE_USE_MOCK_SEARCH_RESULTS=true
    let items = getMergedMockProducts();
    if (category && category !== 'all') {
      items = items.filter((p) => p.category === category || p.subCategory === category);
    }
    if (gender && gender !== 'all') {
      items = items.filter((p) => p.gender === gender || p.gender === 'unisex');
    }
    if (search && search.trim()) {
      const q = search.toLowerCase().trim();
      items = items.filter(
        (p) =>
          p.name.toLowerCase().includes(q) ||
          p.sku.toLowerCase().includes(q) ||
          p.material?.toLowerCase().includes(q)
      );
    }
    if (minPrice > 0) {
      items = items.filter((p) => p.rawPrice >= minPrice);
    }
    if (maxPrice < 5000000) {
      items = items.filter((p) => p.rawPrice <= maxPrice);
    }
    if (size && size !== 'all') {
      items = items.filter((p) => p.sizes?.some((s) => s.size === size && s.stock > 0));
    }

    switch (sort) {
      case 'price-asc':
        items.sort((a, b) => a.rawPrice - b.rawPrice);
        break;
      case 'price-desc':
        items.sort((a, b) => b.rawPrice - a.rawPrice);
        break;
      case 'rating':
        items.sort((a, b) => b.rating - a.rating);
        break;
      case 'newest':
        items.sort((a, b) => (b.badge === 'Mới về' ? 1 : 0) - (a.badge === 'Mới về' ? 1 : 0));
        break;
      case 'popular':
      default:
        items.sort((a, b) => (b.badge === 'Bán chạy' ? 1 : 0) - (a.badge === 'Bán chạy' ? 1 : 0));
        break;
    }

    const total = items.length;
    const startIndex = (page - 1) * limit;
    return {
      success: true,
      data: items.slice(startIndex, startIndex + limit),
      pagination: {
        page,
        limit,
        total,
        totalPages: Math.max(1, Math.ceil(total / limit)),
      },
    };
  },

  getAdminProducts: async ({
    category = 'all',
    search = '',
    sort = 'popular',
    minPrice = 0,
    maxPrice = 5000000,
    size = 'all',
    gender = 'all',
    status,
    includeInactive = true,
    page = 1,
    limit = 20,
    signal,
  } = {}) => {
    try {
      const response = await apiClient.get('/admin/products', {
        params: {
          category,
          search: search || undefined,
          sort,
          minPrice: minPrice > 0 ? minPrice : undefined,
          maxPrice: maxPrice < 5000000 ? maxPrice : undefined,
          size,
          gender,
          status: status || undefined,
          includeInactive,
          page,
          limit,
        },
        signal,
      });
      if (response.data && response.data.success && response.data.data) {
        return normalizePageResult(response.data.data, limit);
      }
      throw new Error(response.data?.error?.message || 'Không thể tải danh mục sản phẩm quản trị.');
    } catch (err) {
      if (isAbortError(err, signal)) {
        throw err;
      }
      throw new Error(extractApiErrorMessage(err, 'Không thể tải danh mục sản phẩm quản trị.'), { cause: err });
    }
  },

  getProductById: async (id, { signal } = {}) => {
    if (!USE_MOCK_CATALOG) {
      try {
        const response = await apiClient.get(`/products/${encodeURIComponent(id)}`, { signal });
        if (response.data && response.data.success && response.data.data) {
          return { success: true, data: response.data.data };
        }
        throw new Error(response.data?.error?.message || `Không tìm thấy sản phẩm mã ${id}`);
      } catch (err) {
        if (isAbortError(err, signal)) {
          throw err;
        }
        throw new Error(extractApiErrorMessage(err, `Không tìm thấy sản phẩm mã ${id}`), { cause: err });
      }
    }

    const all = getMergedMockProducts();
    const product = all.find((p) => String(p.id) === String(id) || p.sku === id);
    if (!product) {
      throw new Error(`Không tìm thấy sản phẩm mã ${id}`);
    }
    return { success: true, data: product };
  },

  getFeaturedProducts: async (limit = 4, { signal } = {}) => {
    if (!USE_MOCK_CATALOG) {
      try {
        const response = await apiClient.get('/products', {
          params: { sort: 'popular', limit },
          signal,
        });
        if (response.data && response.data.success && response.data.data) {
          return { success: true, data: response.data.data.content || [] };
        }
        throw new Error(response.data?.error?.message || 'Không thể tải sản phẩm nổi bật.');
      } catch (err) {
        if (isAbortError(err, signal)) {
          throw err;
        }
        throw new Error(extractApiErrorMessage(err, 'Không thể tải sản phẩm nổi bật.'), { cause: err });
      }
    }

    const all = getMergedMockProducts();
    return { success: true, data: all.filter((p) => p.featured).slice(0, limit) };
  },

  getRelatedProducts: async (currentId, category, limit = 4, { signal } = {}) => {
    if (!USE_MOCK_CATALOG) {
      try {
        const response = await apiClient.get(`/products/${encodeURIComponent(currentId)}/related`, { signal });
        if (response.data && response.data.success && response.data.data) {
          return { success: true, data: response.data.data };
        }
        throw new Error(response.data?.error?.message || 'Không thể tải sản phẩm liên quan.');
      } catch (err) {
        if (isAbortError(err, signal)) {
          throw err;
        }
        throw new Error(extractApiErrorMessage(err, 'Không thể tải sản phẩm liên quan.'), { cause: err });
      }
    }

    const all = getMergedMockProducts();
    const related = all
      .filter((p) => String(p.id) !== String(currentId) && (p.category === category || p.featured))
      .slice(0, limit);
    return { success: true, data: related };
  },

  getCategories: async ({ signal } = {}) => {
    try {
      const response = await apiClient.get('/categories', { signal });
      if (response.data && response.data.success) {
        return { success: true, data: response.data.data || [] };
      }
      throw new Error(response.data?.error?.message || 'Không thể tải danh mục sản phẩm.');
    } catch (err) {
      if (isAbortError(err, signal)) {
        throw err;
      }
      throw new Error(extractApiErrorMessage(err, 'Không thể tải danh mục sản phẩm.'), { cause: err });
    }
  },

  addProduct: async (newProduct) => {
    try {
      const payload = {
        name: newProduct.name,
        categoryCode: newProduct.category || newProduct.categoryCode || 'upper',
        subCategory: newProduct.subCategory || 'shirt',
        gender: newProduct.gender || 'unisex',
        basePrice: Number(newProduct.rawPrice ?? newProduct.basePrice) || 350000,
        originalPrice:
          Number(newProduct.originalPrice ?? newProduct.rawPrice ?? newProduct.basePrice) || 350000,
        material: newProduct.material || 'Cotton',
        origin: newProduct.origin || 'Việt Nam',
        badge: newProduct.badge || 'Mới về',
        image: newProduct.image || '/samples/cloth-1.jpg',
        gallery: Array.isArray(newProduct.gallery) ? newProduct.gallery : undefined,
        description: newProduct.description || '',
        variants: Array.isArray(newProduct.variants) ? newProduct.variants : undefined,
      };
      const response = await apiClient.post('/admin/products', payload);
      if (response.data && response.data.success) {
        return { success: true, data: response.data.data };
      }
      throw new Error(response.data?.error?.message || 'Không thể tạo sản phẩm mới.');
    } catch (err) {
      throw new Error(extractApiErrorMessage(err, 'Không thể tạo sản phẩm mới.'), { cause: err });
    }
  },

  updateProduct: async (id, payload) => {
    try {
      const response = await apiClient.put(`/admin/products/${encodeURIComponent(id)}`, payload);
      if (response.data && response.data.success) {
        return { success: true, data: response.data.data };
      }
      throw new Error(response.data?.error?.message || 'Không thể cập nhật sản phẩm.');
    } catch (err) {
      throw new Error(extractApiErrorMessage(err, 'Không thể cập nhật sản phẩm.'), { cause: err });
    }
  },

  deleteProduct: async (id) => {
    try {
      const response = await apiClient.delete(`/admin/products/${encodeURIComponent(id)}`);
      if (response.data && response.data.success) {
        return { success: true };
      }
      throw new Error(response.data?.error?.message || 'Không thể xóa sản phẩm.');
    } catch (err) {
      throw new Error(extractApiErrorMessage(err, 'Không thể xóa sản phẩm.'), { cause: err });
    }
  },

  getInventory: async ({ lowStockOnly = false, page = 0, size = 20, signal } = {}) => {
    try {
      const response = await apiClient.get('/admin/inventory', {
        params: { lowStockOnly, page, size },
        signal,
      });
      if (response.data && response.data.success) {
        return response.data.data;
      }
      throw new Error(response.data?.error?.message || 'Không thể tải dữ liệu tồn kho.');
    } catch (err) {
      if (isAbortError(err, signal)) {
        throw err;
      }
      throw new Error(extractApiErrorMessage(err, 'Không thể tải dữ liệu tồn kho.'), { cause: err });
    }
  },

  updateInventory: async (variantId, { stockQuantity, deltaQuantity, priceOverride, active }) => {
    try {
      const response = await apiClient.put(`/admin/inventory/${encodeURIComponent(variantId)}`, {
        stockQuantity,
        deltaQuantity,
        priceOverride,
        active,
      });
      return response.data?.data;
    } catch (err) {
      throw new Error(extractApiErrorMessage(err, 'Không thể cập nhật tồn kho.'), { cause: err });
    }
  },
};

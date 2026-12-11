import { useState, useEffect, useRef, useCallback } from 'react';
import {
  Plus,
  Search,
  Trash2,
  X,
  ChevronLeft,
  ChevronRight,
  Edit2,
  Boxes,
  ShoppingBag,
  AlertCircle,
  CheckCircle2,
  Save,
} from 'lucide-react';
import { catalogService } from '../../services/catalogService';
import { extractApiErrorMessage } from '../../services/apiClient';
import { ImagePreviewModal } from '../../components/common/ImagePreviewModal';
import { resolveImageUrl } from '../../utils/imageUrl';

export default function AdminProducts() {
  const [activeTab, setActiveTab] = useState('products'); // 'products' | 'inventory'
  const [products, setProducts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useState('');
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [totalCount, setTotalCount] = useState(0);

  // Inventory tab state
  const [inventoryItems, setInventoryItems] = useState([]);
  const [inventoryLoading, setInventoryLoading] = useState(false);
  const [inventoryPage, setInventoryPage] = useState(0);
  const [inventoryTotalPages, setInventoryTotalPages] = useState(1);
  const [inventoryTotal, setInventoryTotal] = useState(0);
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [editingVariantId, setEditingVariantId] = useState(null);
  const [variantDraft, setVariantDraft] = useState({
    stockQuantity: 0,
    priceOverride: '',
    active: true,
  });

  // Feedback & Lightbox
  const [feedback, setFeedback] = useState(null); // { type: 'success' | 'error', text: string }
  const [previewItem, setPreviewItem] = useState(null);

  // Add Product modal
  const [showAddModal, setShowAddModal] = useState(false);
  const [savingAdd, setSavingAdd] = useState(false);
  const [addModalError, setAddModalError] = useState('');
  const addDialogRef = useRef(null);
  const [newProduct, setNewProduct] = useState({
    name: '',
    category: 'upper',
    subCategory: 'shirt',
    rawPrice: 450000,
    material: 'Cotton Pima Cao Cấp',
    origin: 'Việt Nam',
    badge: 'Mới về',
    image: '/samples/cloth-1.jpg',
    description: '',
  });

  // Edit Product modal
  const [editingProduct, setEditingProduct] = useState(null);
  const [savingEdit, setSavingEdit] = useState(false);
  const [editModalError, setEditModalError] = useState('');
  const editDialogRef = useRef(null);
  const [editForm, setEditForm] = useState({
    name: '',
    categoryCode: 'upper',
    subCategory: '',
    basePrice: 0,
    originalPrice: 0,
    material: '',
    origin: '',
    badge: '',
    image: '',
    description: '',
    status: 'ACTIVE',
    featured: false,
  });

  const loadProducts = useCallback(
    async (targetPage = page, signal) => {
      setLoading(true);
      try {
        const res = await catalogService.getAdminProducts({
          page: targetPage,
          limit: 20,
          search: searchTerm,
          includeInactive: true,
          signal,
        });
        if (signal?.aborted) return;
        setProducts(res?.data || []);
        if (res?.pagination) {
          setTotalPages(res.pagination.totalPages || 1);
          setTotalCount(res.pagination.total || 0);
        }
      } catch (e) {
        if (signal?.aborted || e?.name === 'AbortError' || e?.code === 'ERR_CANCELED') {
          return;
        }
        setFeedback({
          type: 'error',
          text: extractApiErrorMessage(e, 'Không thể tải danh mục sản phẩm quản trị.'),
        });
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [page, searchTerm]
  );

  const loadInventory = useCallback(
    async (targetPage = inventoryPage, signal) => {
      setInventoryLoading(true);
      try {
        const data = await catalogService.getInventory({
          lowStockOnly,
          page: targetPage,
          size: 20,
          signal,
        });
        if (signal?.aborted) return;
        setInventoryItems(data?.content || []);
        setInventoryTotalPages(data?.totalPages || 1);
        setInventoryTotal(data?.totalElements ?? 0);
      } catch (e) {
        if (signal?.aborted || e?.name === 'AbortError' || e?.code === 'ERR_CANCELED') {
          return;
        }
        setFeedback({
          type: 'error',
          text: extractApiErrorMessage(e, 'Không thể tải danh sách tồn kho.'),
        });
      } finally {
        if (!signal?.aborted) {
          setInventoryLoading(false);
        }
      }
    },
    [inventoryPage, lowStockOnly]
  );

  useEffect(() => {
    if (activeTab !== 'products') return undefined;
    const controller = new AbortController();
    queueMicrotask(() => {
      if (!controller.signal.aborted) {
        loadProducts(page, controller.signal);
      }
    });
    return () => controller.abort();
  }, [activeTab, loadProducts, page]);

  useEffect(() => {
    if (activeTab !== 'inventory') return undefined;
    const controller = new AbortController();
    queueMicrotask(() => {
      if (!controller.signal.aborted) {
        loadInventory(inventoryPage, controller.signal);
      }
    });
    return () => controller.abort();
  }, [activeTab, loadInventory, inventoryPage]);

  useEffect(() => {
    const dialog = addDialogRef.current;
    if (!dialog) return;
    if (showAddModal) {
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [showAddModal]);

  useEffect(() => {
    const dialog = editDialogRef.current;
    if (!dialog) return;
    if (editingProduct) {
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [editingProduct]);

  const handleDialogBackdropClick = (event) => {
    const dialog = event.currentTarget;
    if (!dialog || 'closedBy' in HTMLDialogElement.prototype) return;
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    const isDialogContent =
      rect.top <= event.clientY &&
      event.clientY <= rect.top + rect.height &&
      rect.left <= event.clientX &&
      event.clientX <= rect.left + rect.width;
    if (!isDialogContent) {
      dialog.close();
    }
  };

  const handleDelete = async (id) => {
    if (!window.confirm('Xác nhận ngừng kích hoạt thiết kế này khỏi danh mục công khai?')) return;
    setFeedback(null);
    try {
      await catalogService.deleteProduct(id);
      setFeedback({ type: 'success', text: `Đã ngừng kích hoạt sản phẩm #${id}.` });
      loadProducts(page);
    } catch (e) {
      setFeedback({
        type: 'error',
        text: extractApiErrorMessage(e, 'Không thể ngừng kích hoạt sản phẩm.'),
      });
    }
  };

  const handleAddSubmit = async (e) => {
    e.preventDefault();
    setSavingAdd(true);
    setAddModalError('');
    setFeedback(null);
    try {
      await catalogService.addProduct(newProduct);
      setShowAddModal(false);
      setNewProduct({
        name: '',
        category: 'upper',
        subCategory: 'shirt',
        rawPrice: 450000,
        material: 'Cotton Pima Cao Cấp',
        origin: 'Việt Nam',
        badge: 'Mới về',
        image: '/samples/cloth-1.jpg',
        description: '',
      });
      setFeedback({ type: 'success', text: 'Đã thêm sản phẩm mới thành công.' });
      loadProducts(1);
      setPage(1);
    } catch (err) {
      setAddModalError(extractApiErrorMessage(err, 'Không thể tạo sản phẩm mới.'));
    } finally {
      setSavingAdd(false);
    }
  };

  const openEditModal = async (prod) => {
    setFeedback(null);
    setEditModalError('');
    setEditingProduct(prod);
    setEditForm({
      name: prod.name || '',
      categoryCode: prod.category || 'upper',
      subCategory: prod.subCategory || '',
      basePrice: Number(prod.rawPrice ?? 0),
      originalPrice: Number(prod.originalPrice ?? prod.rawPrice ?? 0),
      material: prod.material || '',
      origin: prod.origin || '',
      badge: prod.badge || '',
      image: prod.image || '',
      description: prod.description || '',
      status: prod.status || 'ACTIVE',
      featured: Boolean(prod.featured),
    });
  };

  const handleEditSubmit = async (e) => {
    e.preventDefault();
    if (!editingProduct) return;
    setSavingEdit(true);
    setEditModalError('');
    setFeedback(null);
    try {
      const payload = {
        name: editForm.name.trim(),
        categoryCode: editForm.categoryCode,
        subCategory: editForm.subCategory || undefined,
        basePrice: Number(editForm.basePrice),
        originalPrice:
          editForm.originalPrice > 0 ? Number(editForm.originalPrice) : undefined,
        material: editForm.material,
        origin: editForm.origin,
        badge: editForm.badge,
        image: editForm.image.trim() || undefined,
        description: editForm.description,
        status: editForm.status,
        featured: Boolean(editForm.featured),
      };
      await catalogService.updateProduct(editingProduct.id, payload);
      setFeedback({
        type: 'success',
        text: `Đã cập nhật thông tin sản phẩm "${editForm.name}".`,
      });
      setEditingProduct(null);
      loadProducts(page);
    } catch (err) {
      setEditModalError(extractApiErrorMessage(err, 'Không thể cập nhật sản phẩm.'));
    } finally {
      setSavingEdit(false);
    }
  };

  const startEditInventory = (item) => {
    setEditingVariantId(item.variantId);
    setVariantDraft({
      stockQuantity: Number(item.stockQuantity ?? 0),
      priceOverride: item.effectivePrice != null ? String(item.effectivePrice) : '',
      active: item.active !== false,
    });
  };

  const handleSaveInventory = async (variantId) => {
    setFeedback(null);
    try {
      const parsedPrice =
        variantDraft.priceOverride !== '' && Number(variantDraft.priceOverride) > 0
          ? Number(variantDraft.priceOverride)
          : undefined;
      await catalogService.updateInventory(variantId, {
        stockQuantity: Math.max(0, Number(variantDraft.stockQuantity) || 0),
        priceOverride: parsedPrice,
        active: Boolean(variantDraft.active),
      });
      setEditingVariantId(null);
      setFeedback({ type: 'success', text: `Đã cập nhật tồn kho biến thể #${variantId}.` });
      loadInventory(inventoryPage);
    } catch (err) {
      setFeedback({
        type: 'error',
        text: extractApiErrorMessage(err, 'Không thể cập nhật tồn kho.'),
      });
    }
  };

  return (
    <div className="max-w-7xl mx-auto w-full space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between pb-6 border-b border-[#E5E0D8] gap-4">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.24em] text-[#C05A39] mb-1">
            DANH MỤC HÀNG HÓA
          </p>
          <h1 className="font-serif-luxury text-2xl sm:text-3xl font-normal text-[#161514]">
            Quản Lý Sản Phẩm &amp; Tồn Kho
          </h1>
          <p className="text-xs text-[#6B655D] mt-1">
            Cập nhật thông tin thiết kế, giá bán, trạng thái hiển thị và tồn kho từng biến thể
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          <div className="inline-flex border border-[#D8D2C5] bg-white">
            <button
              type="button"
              onClick={() => setActiveTab('products')}
              className={`inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold uppercase tracking-wider cursor-pointer transition-colors ${
                activeTab === 'products'
                  ? 'bg-[#161514] text-[#FAF8F5]'
                  : 'text-[#6B655D] hover:text-[#161514]'
              }`}
            >
              <ShoppingBag className="w-3.5 h-3.5" />
              <span>Sản phẩm</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('inventory')}
              className={`inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold uppercase tracking-wider cursor-pointer transition-colors ${
                activeTab === 'inventory'
                  ? 'bg-[#161514] text-[#FAF8F5]'
                  : 'text-[#6B655D] hover:text-[#161514]'
              }`}
            >
              <Boxes className="w-3.5 h-3.5" />
              <span>Tồn kho</span>
            </button>
          </div>

          {activeTab === 'products' && (
            <button
              type="button"
              onClick={() => {
                setAddModalError('');
                setShowAddModal(true);
              }}
              className="inline-flex items-center gap-2 px-5 py-2.5 bg-[#161514] hover:bg-[#2A2725] text-[#FAF8F5] text-xs font-semibold uppercase tracking-wider transition-all cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              <span>Thêm sản phẩm mới</span>
            </button>
          )}
        </div>
      </div>

      {feedback && (
        <div
          className={`flex items-center justify-between gap-3 border px-4 py-3 text-xs ${
            feedback.type === 'error'
              ? 'border-[#C05A39]/40 bg-[#C05A39]/10 text-[#C05A39]'
              : 'border-emerald-300 bg-emerald-50 text-emerald-800'
          }`}
        >
          <div className="flex items-center gap-2">
            {feedback.type === 'error' ? (
              <AlertCircle className="w-4 h-4 shrink-0" />
            ) : (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            )}
            <span>{feedback.text}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="p-0.5 opacity-70 hover:opacity-100 cursor-pointer"
            aria-label="Đóng thông báo"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {activeTab === 'products' ? (
        <>
          {/* Search & Stats Bar */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="relative max-w-md w-full">
              <input
                type="text"
                placeholder="Tìm theo tên thiết kế, mã SKU, chất liệu..."
                value={searchTerm}
                onChange={(e) => {
                  setSearchTerm(e.target.value);
                  setPage(1);
                }}
                className="w-full pl-9 pr-4 py-2.5 bg-white border border-[#D8D2C5] text-xs text-[#161514] placeholder-[#8C8476] focus:outline-none focus:border-[#161514]"
              />
              <Search className="w-4 h-4 text-[#8C8476] absolute left-3 top-2.5" />
            </div>

            <span className="text-xs text-[#6B655D]">
              Hiển thị <strong className="text-[#161514]">{products.length}</strong> /{' '}
              <strong className="text-[#161514]">{(totalCount || products.length).toLocaleString('vi-VN')}</strong> thiết kế
            </span>
          </div>

          {/* Table */}
          <div className="border border-[#E5E0D8] bg-white overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-[#FAF8F5] border-b border-[#E5E0D8] text-[#6B655D] font-semibold uppercase tracking-wider text-[10.5px]">
                    <th className="p-3.5">Hình ảnh</th>
                    <th className="p-3.5">Mã SKU</th>
                    <th className="p-3.5">Tên thiết kế</th>
                    <th className="p-3.5">Phân nhóm</th>
                    <th className="p-3.5">Giá niêm yết</th>
                    <th className="p-3.5">Trạng thái</th>
                    <th className="p-3.5 text-right">Thao tác</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5E0D8] text-[#2A2724]">
                  {loading ? (
                    <tr>
                      <td colSpan={7} className="p-10 text-center text-[#8C8476]">
                        Đang tải danh mục sản phẩm...
                      </td>
                    </tr>
                  ) : products.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="p-10 text-center text-[#8C8476]">
                        Không tìm thấy sản phẩm phù hợp.
                      </td>
                    </tr>
                  ) : (
                    products.map((prod) => {
                      const isInactive = String(prod.status || 'ACTIVE').toUpperCase() === 'INACTIVE';
                      return (
                        <tr key={prod.id} className="hover:bg-[#FAF8F5]/70 transition-colors">
                          <td className="p-3">
                            <button
                              type="button"
                              onClick={() =>
                                setPreviewItem({
                                  imageUrl: resolveImageUrl(prod.image),
                                  title: prod.name,
                                })
                              }
                              title="Nhấn để phóng to ảnh"
                              className="w-12 h-16 bg-[#F3EFE6] border border-[#E5E0D8] overflow-hidden cursor-zoom-in block"
                            >
                              <img
                                src={resolveImageUrl(prod.image)}
                                alt={prod.name}
                                className="w-full h-full object-cover"
                                onError={(e) => {
                                  e.currentTarget.onerror = null;
                                  e.currentTarget.src = '/samples/cloth-1.jpg';
                                }}
                              />
                            </button>
                          </td>
                          <td className="p-3 font-mono font-semibold text-[#161514]">{prod.sku}</td>
                          <td className="p-3 font-medium text-[#161514] max-w-xs">
                            <p>{prod.name}</p>
                            {prod.material && (
                              <p className="text-[11px] text-[#8C8476] truncate mt-0.5">{prod.material}</p>
                            )}
                          </td>
                          <td className="p-3">
                            <span className="px-2.5 py-0.5 border border-[#E5E0D8] bg-[#FAF8F5] text-[#161514] text-[10px] font-semibold uppercase tracking-wider">
                              {prod.category}
                            </span>
                          </td>
                          <td className="p-3 font-semibold text-[#161514]">{prod.price}</td>
                          <td className="p-3">
                            <span
                              className={`px-2 py-0.5 border text-[10px] font-semibold uppercase tracking-wider ${
                                isInactive
                                  ? 'border-rose-200 bg-rose-50 text-rose-700'
                                  : 'border-emerald-200 bg-emerald-50 text-emerald-800'
                              }`}
                            >
                              {isInactive ? 'Ngừng bán' : 'Đang bán'}
                            </span>
                          </td>
                          <td className="p-3 text-right">
                            <div className="inline-flex items-center gap-1">
                              <button
                                type="button"
                                onClick={() => openEditModal(prod)}
                                className="p-1.5 text-[#6B655D] hover:text-[#161514] transition-colors cursor-pointer"
                                title="Chỉnh sửa sản phẩm"
                              >
                                <Edit2 className="w-4 h-4" />
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDelete(prod.id)}
                                className="p-1.5 text-[#8C8476] hover:text-[#C05A39] transition-colors cursor-pointer"
                                title="Ngừng kích hoạt sản phẩm"
                              >
                                <Trash2 className="w-4 h-4" />
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {totalPages > 1 && (
              <div className="p-4 border-t border-[#E5E0D8] bg-[#FAF8F5] flex flex-col sm:flex-row items-center justify-between gap-3 text-xs">
                <span className="text-[#6B655D]">
                  Trang <strong className="text-[#161514]">{page}</strong> /{' '}
                  <strong className="text-[#161514]">{totalPages}</strong> (Tổng{' '}
                  <strong className="text-[#161514]">{totalCount.toLocaleString('vi-VN')}</strong> thiết kế)
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={page <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    className={`inline-flex items-center gap-1 px-3 py-1.5 border text-xs font-semibold uppercase tracking-wider ${
                      page <= 1
                        ? 'border-[#E5E0D8] text-[#D8D2C5] bg-[#F7F5F0] cursor-not-allowed'
                        : 'border-[#D8D2C5] bg-white text-[#161514] hover:border-[#161514] cursor-pointer'
                    }`}
                  >
                    <ChevronLeft className="w-3.5 h-3.5" />
                    <span>Trước</span>
                  </button>
                  <button
                    type="button"
                    disabled={page >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    className={`inline-flex items-center gap-1 px-3 py-1.5 border text-xs font-semibold uppercase tracking-wider ${
                      page >= totalPages
                        ? 'border-[#E5E0D8] text-[#D8D2C5] bg-[#F7F5F0] cursor-not-allowed'
                        : 'border-[#D8D2C5] bg-white text-[#161514] hover:border-[#161514] cursor-pointer'
                    }`}
                  >
                    <span>Sau</span>
                    <ChevronRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}
          </div>
        </>
      ) : (
        /* Inventory Tab */
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-4 border border-[#E5E0D8] bg-white p-4">
            <label className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#161514] cursor-pointer">
              <input
                type="checkbox"
                checked={lowStockOnly}
                onChange={(e) => {
                  setLowStockOnly(e.target.checked);
                  setInventoryPage(0);
                }}
                className="w-4 h-4 accent-[#C05A39] cursor-pointer"
              />
              <span>Chỉ hiện biến thể sắp hết hàng (&le; 10)</span>
            </label>
            <span className="text-xs text-[#6B655D]">
              Tổng biến thể: <strong className="text-[#161514]">{inventoryTotal}</strong>
            </span>
          </div>

          <div className="border border-[#E5E0D8] bg-white overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-[#FAF8F5] border-b border-[#E5E0D8] text-[#6B655D] font-semibold uppercase tracking-wider text-[10.5px]">
                    <th className="p-3.5">Sản phẩm</th>
                    <th className="p-3.5">SKU biến thể</th>
                    <th className="p-3.5">Phiên bản</th>
                    <th className="p-3.5">Giá áp dụng (VND)</th>
                    <th className="p-3.5">Tồn kho</th>
                    <th className="p-3.5">Trạng thái</th>
                    <th className="p-3.5 text-right">Cập nhật</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5E0D8] text-[#2A2724]">
                  {inventoryLoading ? (
                    <tr>
                      <td colSpan={7} className="p-10 text-center text-[#8C8476]">
                        Đang tải dữ liệu tồn kho...
                      </td>
                    </tr>
                  ) : inventoryItems.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="p-10 text-center text-[#8C8476]">
                        Không có biến thể nào phù hợp.
                      </td>
                    </tr>
                  ) : (
                    inventoryItems.map((item) => {
                      const isEditingRow = editingVariantId === item.variantId;
                      return (
                        <tr key={item.variantId} className="hover:bg-[#FAF8F5]/70 transition-colors">
                          <td className="p-3">
                            <div className="flex items-center gap-3">
                              <button
                                type="button"
                                onClick={() =>
                                  setPreviewItem({
                                    imageUrl: resolveImageUrl(item.primaryImage),
                                    title: item.productName,
                                  })
                                }
                                title="Nhấn để phóng to ảnh"
                                className="w-10 h-12 bg-[#F3EFE6] border border-[#E5E0D8] overflow-hidden shrink-0 cursor-zoom-in block"
                              >
                                <img
                                  src={resolveImageUrl(item.primaryImage)}
                                  alt={item.productName}
                                  className="w-full h-full object-cover"
                                  onError={(e) => {
                                    e.currentTarget.onerror = null;
                                    e.currentTarget.src = '/samples/cloth-1.jpg';
                                  }}
                                />
                              </button>
                              <div className="min-w-0">
                                <p className="font-medium text-[#161514] truncate max-w-[200px]">
                                  {item.productName}
                                </p>
                                <p className="text-[10.5px] font-mono text-[#8C8476]">
                                  {item.productSku}
                                </p>
                              </div>
                            </div>
                          </td>
                          <td className="p-3 font-mono text-[#161514]">{item.variantSku}</td>
                          <td className="p-3">
                            <span className="font-semibold">{item.size}</span>
                            {item.color && <span className="text-[#6B655D]"> / {item.color}</span>}
                          </td>
                          <td className="p-3">
                            {isEditingRow ? (
                              <input
                                type="number"
                                min={1}
                                value={variantDraft.priceOverride}
                                onChange={(e) =>
                                  setVariantDraft((d) => ({ ...d, priceOverride: e.target.value }))
                                }
                                className="w-28 px-2 py-1 border border-[#161514] bg-white text-xs"
                              />
                            ) : (
                              <span className="font-semibold text-[#161514]">
                                {Number(item.effectivePrice ?? 0).toLocaleString('vi-VN')}₫
                              </span>
                            )}
                          </td>
                          <td className="p-3">
                            {isEditingRow ? (
                              <input
                                type="number"
                                min={0}
                                value={variantDraft.stockQuantity}
                                onChange={(e) =>
                                  setVariantDraft((d) => ({ ...d, stockQuantity: e.target.value }))
                                }
                                className="w-20 px-2 py-1 border border-[#161514] bg-white text-xs"
                              />
                            ) : (
                              <span
                                className={`font-semibold ${
                                  item.stockQuantity <= 0
                                    ? 'text-rose-700'
                                    : item.lowStock
                                      ? 'text-[#C05A39]'
                                      : 'text-[#161514]'
                                }`}
                              >
                                {item.stockQuantity}
                              </span>
                            )}
                          </td>
                          <td className="p-3">
                            {isEditingRow ? (
                              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                                <input
                                  type="checkbox"
                                  checked={variantDraft.active}
                                  onChange={(e) =>
                                    setVariantDraft((d) => ({ ...d, active: e.target.checked }))
                                  }
                                  className="accent-[#161514]"
                                />
                                <span>{variantDraft.active ? 'Bật' : 'Tắt'}</span>
                              </label>
                            ) : (
                              <span
                                className={`px-2 py-0.5 border text-[10px] font-semibold uppercase ${
                                  item.active !== false
                                    ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                                    : 'border-rose-200 bg-rose-50 text-rose-700'
                                }`}
                              >
                                {item.active !== false ? 'Hoạt động' : 'Đã tắt'}
                              </span>
                            )}
                          </td>
                          <td className="p-3 text-right">
                            {isEditingRow ? (
                              <div className="inline-flex items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => handleSaveInventory(item.variantId)}
                                  className="inline-flex items-center gap-1 px-2.5 py-1 bg-[#161514] text-[#FAF8F5] text-[10.5px] font-semibold uppercase cursor-pointer"
                                >
                                  <Save className="w-3 h-3" />
                                  <span>Lưu</span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setEditingVariantId(null)}
                                  className="px-2 py-1 border border-[#D8D2C5] text-[#6B655D] text-[10.5px] uppercase cursor-pointer"
                                >
                                  Hủy
                                </button>
                              </div>
                            ) : (
                              <button
                                type="button"
                                onClick={() => startEditInventory(item)}
                                className="inline-flex items-center gap-1 px-2.5 py-1 border border-[#D8D2C5] hover:border-[#161514] text-[#161514] text-[10.5px] font-semibold uppercase cursor-pointer"
                              >
                                <Edit2 className="w-3 h-3" />
                                <span>Sửa</span>
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>

            {inventoryTotalPages > 1 && (
              <div className="p-4 border-t border-[#E5E0D8] bg-[#FAF8F5] flex items-center justify-between text-xs">
                <span className="text-[#6B655D]">
                  Trang <strong className="text-[#161514]">{inventoryPage + 1}</strong> /{' '}
                  <strong className="text-[#161514]">{inventoryTotalPages}</strong>
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={inventoryPage <= 0}
                    onClick={() => setInventoryPage((p) => Math.max(0, p - 1))}
                    className="inline-flex items-center gap-1 px-3 py-1.5 border border-[#D8D2C5] bg-white text-[#161514] disabled:opacity-40 cursor-pointer"
                  >
                    <ChevronLeft className="w-3.5 h-3.5" />
                    <span>Trước</span>
                  </button>
                  <button
                    type="button"
                    disabled={inventoryPage >= inventoryTotalPages - 1}
                    onClick={() => setInventoryPage((p) => p + 1)}
                    className="inline-flex items-center gap-1 px-3 py-1.5 border border-[#D8D2C5] bg-white text-[#161514] disabled:opacity-40 cursor-pointer"
                  >
                    <span>Sau</span>
                    <ChevronRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Add Product Modal */}
      <dialog
        ref={addDialogRef}
        {...{ closedby: 'any' }}
        aria-labelledby="admin-add-product-title"
        onClose={() => setShowAddModal(false)}
        onClick={handleDialogBackdropClick}
        className="m-auto w-[min(92vw,520px)] bg-[#FAF8F5] p-0 text-[#161514] border border-[#E5E0D8] shadow-2xl backdrop:bg-[#161514]/70 backdrop:backdrop-blur-xs"
      >
        <div className="p-6">
          <div className="flex items-center justify-between pb-3 border-b border-[#E5E0D8]">
            <h3
              id="admin-add-product-title"
              className="font-serif-luxury text-xl font-normal text-[#161514]"
            >
              Thêm Sản Phẩm Mới
            </h3>
            <button
              type="button"
              onClick={() => setShowAddModal(false)}
              aria-label="Đóng biểu mẫu thêm sản phẩm"
              className="p-1 text-[#8C8476] hover:text-[#161514] cursor-pointer"
            >
              <X className="w-5 h-5" />
            </button>
          </div>

          <form onSubmit={handleAddSubmit} className="pt-4 space-y-4 text-xs">
            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                Tên sản phẩm *
              </label>
              <input
                type="text"
                required
                value={newProduct.name}
                onChange={(e) => setNewProduct({ ...newProduct, name: e.target.value })}
                placeholder="Ví dụ: Áo Sơ Mi Lụa Dệt Kim"
                className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Danh mục
                </label>
                <select
                  value={newProduct.category}
                  onChange={(e) => setNewProduct({ ...newProduct, category: e.target.value })}
                  className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                >
                  <option value="upper">Áo &amp; Tops (Upper)</option>
                  <option value="lower">Quần &amp; Chân váy (Lower)</option>
                  <option value="dress">Đầm &amp; Đồ bộ (Dress)</option>
                  <option value="outerwear">Áo khoác (Outerwear)</option>
                </select>
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Giá niêm yết (VND) *
                </label>
                <input
                  type="number"
                  required
                  min={1}
                  value={newProduct.rawPrice}
                  onChange={(e) => setNewProduct({ ...newProduct, rawPrice: Number(e.target.value) })}
                  className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                />
              </div>
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                Chất liệu sợi vải
              </label>
              <input
                type="text"
                value={newProduct.material}
                onChange={(e) => setNewProduct({ ...newProduct, material: e.target.value })}
                placeholder="Ví dụ: 100% Cotton Pima tự nhiên"
                className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
              />
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                Đường dẫn hình ảnh
              </label>
              <input
                type="text"
                value={newProduct.image}
                onChange={(e) => setNewProduct({ ...newProduct, image: e.target.value })}
                className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
              />
            </div>

            {addModalError && (
              <div className="flex items-start gap-2 border border-[#C05A39]/40 bg-[#C05A39]/10 px-3 py-2.5 text-xs text-[#C05A39]">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{addModalError}</span>
              </div>
            )}

            <div className="pt-4 border-t border-[#E5E0D8] flex justify-end gap-2.5">
              <button
                type="button"
                onClick={() => setShowAddModal(false)}
                className="px-4 py-2.5 border border-[#D8D2C5] bg-white text-[#161514] hover:border-[#161514] uppercase tracking-wider font-semibold cursor-pointer"
              >
                Hủy
              </button>
              <button
                type="submit"
                disabled={savingAdd}
                className="px-5 py-2.5 bg-[#161514] hover:bg-[#2A2725] text-[#FAF8F5] font-semibold uppercase tracking-wider cursor-pointer disabled:opacity-50"
              >
                {savingAdd ? 'Đang lưu...' : 'Lưu sản phẩm'}
              </button>
            </div>
          </form>
        </div>
      </dialog>

      {/* Edit Product Modal */}
      <dialog
        ref={editDialogRef}
        {...{ closedby: 'any' }}
        aria-labelledby="admin-edit-product-title"
        onClose={() => setEditingProduct(null)}
        onClick={handleDialogBackdropClick}
        className="m-auto w-[min(92vw,580px)] bg-[#FAF8F5] p-0 text-[#161514] border border-[#E5E0D8] shadow-2xl backdrop:bg-[#161514]/70 backdrop:backdrop-blur-xs"
      >
        {editingProduct && (
          <div className="p-6 max-h-[88vh] overflow-y-auto">
            <div className="flex items-center justify-between pb-3 border-b border-[#E5E0D8]">
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-[#C05A39]">
                  CẬP NHẬT THIẾT KẾ #{editingProduct.sku}
                </p>
                <h3
                  id="admin-edit-product-title"
                  className="font-serif-luxury text-xl font-normal text-[#161514]"
                >
                  Chỉnh Sửa Sản Phẩm
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setEditingProduct(null)}
                aria-label="Đóng biểu mẫu chỉnh sửa"
                className="p-1 text-[#8C8476] hover:text-[#161514] cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleEditSubmit} className="pt-4 space-y-4 text-xs">
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Tên sản phẩm *
                </label>
                <input
                  type="text"
                  required
                  value={editForm.name}
                  onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                  className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                    Danh mục
                  </label>
                  <select
                    value={editForm.categoryCode}
                    onChange={(e) => setEditForm({ ...editForm, categoryCode: e.target.value })}
                    className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                  >
                    <option value="upper">Áo &amp; Tops (Upper)</option>
                    <option value="lower">Quần &amp; Chân váy (Lower)</option>
                    <option value="dress">Đầm &amp; Đồ bộ (Dress)</option>
                    <option value="outerwear">Áo khoác (Outerwear)</option>
                    <option value="accessories">Phụ kiện (Accessories)</option>
                  </select>
                </div>

                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                    Trạng thái hiển thị
                  </label>
                  <select
                    value={editForm.status}
                    onChange={(e) => setEditForm({ ...editForm, status: e.target.value })}
                    className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                  >
                    <option value="ACTIVE">Đang bán (ACTIVE)</option>
                    <option value="INACTIVE">Ngừng bán (INACTIVE)</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                    Giá bán (VND) *
                  </label>
                  <input
                    type="number"
                    required
                    min={1}
                    value={editForm.basePrice}
                    onChange={(e) => setEditForm({ ...editForm, basePrice: Number(e.target.value) })}
                    className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                  />
                </div>

                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                    Giá gốc (VND)
                  </label>
                  <input
                    type="number"
                    min={0}
                    value={editForm.originalPrice}
                    onChange={(e) =>
                      setEditForm({ ...editForm, originalPrice: Number(e.target.value) })
                    }
                    className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                    Chất liệu
                  </label>
                  <input
                    type="text"
                    value={editForm.material}
                    onChange={(e) => setEditForm({ ...editForm, material: e.target.value })}
                    className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                    Nhãn nổi bật
                  </label>
                  <input
                    type="text"
                    value={editForm.badge}
                    onChange={(e) => setEditForm({ ...editForm, badge: e.target.value })}
                    className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Đường dẫn ảnh chính
                </label>
                <input
                  type="text"
                  value={editForm.image}
                  onChange={(e) => setEditForm({ ...editForm, image: e.target.value })}
                  className="w-full px-3 py-2.5 bg-white border border-[#D8D2C5] text-[#161514] focus:outline-none focus:border-[#161514]"
                />
              </div>

              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={editForm.featured}
                  onChange={(e) => setEditForm({ ...editForm, featured: e.target.checked })}
                  className="accent-[#161514]"
                />
                <span className="font-semibold uppercase tracking-wider text-[11px] text-[#161514]">
                  Hiển thị trong mục Thiết Kế Nổi Bật
                </span>
              </label>

              {editModalError && (
                <div className="flex items-start gap-2 border border-[#C05A39]/40 bg-[#C05A39]/10 px-3 py-2.5 text-xs text-[#C05A39]">
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>{editModalError}</span>
                </div>
              )}

              <div className="pt-4 border-t border-[#E5E0D8] flex justify-end gap-2.5">
                <button
                  type="button"
                  onClick={() => setEditingProduct(null)}
                  className="px-4 py-2.5 border border-[#D8D2C5] bg-white text-[#161514] hover:border-[#161514] uppercase tracking-wider font-semibold cursor-pointer"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={savingEdit}
                  className="px-5 py-2.5 bg-[#161514] hover:bg-[#2A2725] text-[#FAF8F5] font-semibold uppercase tracking-wider cursor-pointer disabled:opacity-50"
                >
                  {savingEdit ? 'Đang lưu...' : 'Lưu thay đổi'}
                </button>
              </div>
            </form>
          </div>
        )}
      </dialog>

      {previewItem && (
        <ImagePreviewModal
          imageUrl={previewItem.imageUrl}
          alt={previewItem.title}
          title={previewItem.title}
          onClose={() => setPreviewItem(null)}
        />
      )}
    </div>
  );
}

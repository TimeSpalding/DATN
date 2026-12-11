import { useState, useEffect, useRef, useCallback } from 'react';
import {
  Search,
  Eye,
  X,
  ChevronLeft,
  ChevronRight,
  AlertCircle,
  CheckCircle2,
} from 'lucide-react';
import { orderService } from '../../services/orderService';
import { extractApiErrorMessage } from '../../services/apiClient';
import { ImagePreviewModal } from '../../components/common/ImagePreviewModal';
import { resolveImageUrl } from '../../utils/imageUrl';

export default function AdminOrders() {
  const [orders, setOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [page, setPage] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [totalElements, setTotalElements] = useState(0);
  const [feedback, setFeedback] = useState(null);

  const [selectedOrder, setSelectedOrder] = useState(null);
  const [modalDraft, setModalDraft] = useState({
    orderStatus: 'pending',
    paymentStatus: 'pending',
    trackingNumber: '',
  });
  const [savingModal, setSavingModal] = useState(false);
  const [modalError, setModalError] = useState('');
  const [previewItem, setPreviewItem] = useState(null);
  const detailDialogRef = useRef(null);

  const fetchOrders = useCallback(
    async (targetPage = page, signal) => {
      setLoading(true);
      try {
        const res = await orderService.getAllOrdersAdmin({
          page: targetPage,
          size: 20,
          status: statusFilter,
          signal,
        });
        if (signal?.aborted) return;
        setOrders(res?.data || []);
        if (res?.pagination) {
          setTotalPages(res.pagination.totalPages || 1);
          setTotalElements(res.pagination.totalElements ?? 0);
        }
      } catch (e) {
        if (signal?.aborted || e?.name === 'AbortError' || e?.code === 'ERR_CANCELED') {
          return;
        }
        setFeedback({
          type: 'error',
          text: extractApiErrorMessage(e, 'Không thể tải danh sách đơn hàng.'),
        });
      } finally {
        if (!signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [page, statusFilter]
  );

  useEffect(() => {
    const controller = new AbortController();
    queueMicrotask(() => {
      if (!controller.signal.aborted) {
        fetchOrders(page, controller.signal);
      }
    });
    return () => controller.abort();
  }, [fetchOrders, page]);

  useEffect(() => {
    const dialog = detailDialogRef.current;
    if (!dialog) return;
    if (selectedOrder) {
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [selectedOrder]);

  const handleBackdropClick = (event) => {
    const dialog = detailDialogRef.current;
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

  const openOrderModal = (order) => {
    setSelectedOrder(order);
    setModalError('');
    setModalDraft({
      orderStatus: String(order.orderStatus || order.status || 'pending').toLowerCase(),
      paymentStatus: String(order.paymentStatus || 'pending').toLowerCase(),
      trackingNumber: order.trackingNumber || '',
    });
  };

  const handleStatusChange = async (orderId, newStatus) => {
    setFeedback(null);
    try {
      const res = await orderService.updateOrderStatus(orderId, newStatus);
      setFeedback({
        type: 'success',
        text: `Đã cập nhật trạng thái đơn hàng #${res?.data?.orderNumber || orderId}.`,
      });
      fetchOrders(page);
    } catch (err) {
      const msg = extractApiErrorMessage(err, 'Không thể chuyển trạng thái đơn hàng này.');
      setFeedback({ type: 'error', text: msg });
    }
  };

  const handleSaveOrderDetails = async (e) => {
    e.preventDefault();
    if (!selectedOrder) return;
    setSavingModal(true);
    setModalError('');
    try {
      const currentOrderStatus = String(
        selectedOrder.orderStatus || selectedOrder.status || 'pending'
      ).toLowerCase();
      const payload = {
        paymentStatus: modalDraft.paymentStatus,
        trackingNumber: modalDraft.trackingNumber.trim(),
      };
      if (modalDraft.orderStatus !== currentOrderStatus) {
        payload.orderStatus = modalDraft.orderStatus;
      }

      const res = await orderService.updateOrderStatus(selectedOrder.id, payload);
      if (res?.data) {
        setSelectedOrder(res.data);
      }
      setFeedback({
        type: 'success',
        text: `Đã cập nhật đơn hàng #${selectedOrder.orderNumber || selectedOrder.id}.`,
      });
      fetchOrders(page);
    } catch (err) {
      setModalError(extractApiErrorMessage(err, 'Không thể cập nhật thông tin đơn hàng.'));
    } finally {
      setSavingModal(false);
    }
  };

  const filteredOrders = orders.filter((o) => {
    const q = searchTerm.toLowerCase();
    if (!q) return true;
    const orderCode = (o.orderNumber || String(o.id)).toLowerCase();
    return (
      orderCode.includes(q) ||
      o.customer?.fullName?.toLowerCase().includes(q) ||
      o.customer?.phone?.includes(q)
    );
  });

  const getStatusClassName = (rawStatus) => {
    switch (rawStatus) {
      case 'delivered':
        return 'bg-emerald-50 text-emerald-800 border-emerald-200';
      case 'shipping':
        return 'bg-amber-50 text-amber-800 border-amber-200';
      case 'processing':
      case 'confirmed':
        return 'bg-[#F3EFE6] text-[#161514] border-[#D8D2C5]';
      case 'cancelled':
        return 'bg-rose-50 text-rose-800 border-rose-200';
      default:
        return 'bg-[#FAF8F5] text-[#6B655D] border-[#D8D2C5]';
    }
  };

  return (
    <div className="max-w-7xl mx-auto w-full space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between pb-6 border-b border-[#E5E0D8] gap-4">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.24em] text-[#C05A39] mb-1">
            ĐIỀU PHỐI VẬN ĐƠN
          </p>
          <h1 className="font-serif-luxury text-2xl sm:text-3xl font-normal text-[#161514]">
            Quản Lý Đơn Đặt Hàng
          </h1>
          <p className="text-xs text-[#6B655D] mt-1">
            Cập nhật tiến độ xác nhận, đóng gói, vận chuyển và bàn giao đơn hàng trên toàn hệ thống
          </p>
        </div>

        <span className="text-xs text-[#6B655D] bg-white px-3.5 py-2 border border-[#E5E0D8] self-start sm:self-auto">
          Tổng số: <strong className="text-[#161514]">{totalElements}</strong> đơn hàng
        </span>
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

      {/* Filter / Search */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="relative max-w-md w-full">
          <input
            type="text"
            placeholder="Tìm theo mã đơn hàng, họ tên khách hoặc số điện thoại..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full pl-9 pr-4 py-2.5 bg-white border border-[#D8D2C5] text-xs text-[#161514] placeholder-[#8C8476] focus:outline-none focus:border-[#161514]"
          />
          <Search className="w-4 h-4 text-[#8C8476] absolute left-3 top-2.5" />
        </div>

        <div className="flex items-center gap-2">
          <span className="text-xs text-[#6B655D]">Trạng thái:</span>
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setPage(0);
            }}
            className="px-3 py-2.5 bg-white border border-[#D8D2C5] text-xs text-[#161514] focus:outline-none focus:border-[#161514] cursor-pointer"
          >
            <option value="ALL">Tất cả trạng thái</option>
            <option value="PENDING">Chờ xác nhận</option>
            <option value="CONFIRMED">Đã xác nhận</option>
            <option value="PROCESSING">Đang đóng gói</option>
            <option value="SHIPPING">Đang giao hàng</option>
            <option value="DELIVERED">Đã giao hàng</option>
            <option value="CANCELLED">Đã hủy</option>
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="border border-[#E5E0D8] bg-white overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-[#FAF8F5] border-b border-[#E5E0D8] text-[#6B655D] font-semibold uppercase tracking-wider text-[10.5px]">
                <th className="p-3.5">Mã đơn</th>
                <th className="p-3.5">Khách hàng</th>
                <th className="p-3.5">Điện thoại</th>
                <th className="p-3.5">Tổng thanh toán</th>
                <th className="p-3.5">Hình thức</th>
                <th className="p-3.5">Ngày đặt</th>
                <th className="p-3.5">Trạng thái xử lý</th>
                <th className="p-3.5 text-right">Chi tiết</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5E0D8] text-[#2A2724]">
              {loading ? (
                <tr>
                  <td colSpan={8} className="p-10 text-center text-[#8C8476]">
                    Đang tải danh sách đơn hàng...
                  </td>
                </tr>
              ) : filteredOrders.length === 0 ? (
                <tr>
                  <td colSpan={8} className="p-10 text-center text-[#8C8476]">
                    Không tìm thấy đơn hàng nào khớp bộ lọc.
                  </td>
                </tr>
              ) : (
                filteredOrders.map((order) => {
                  const currentStatus = String(
                    order.orderStatus || order.status || 'pending'
                  ).toLowerCase();

                  return (
                    <tr key={order.id || order.orderNumber} className="hover:bg-[#FAF8F5]/70 transition-colors">
                      <td className="p-3.5 font-mono font-semibold text-[#161514]">
                        {order.orderNumber || order.id}
                      </td>
                      <td className="p-3.5 font-medium text-[#161514]">
                        {order.customer?.fullName || 'Khách vãng lai'}
                      </td>
                      <td className="p-3.5 text-[#6B655D]">{order.customer?.phone || 'N/A'}</td>
                      <td className="p-3.5 font-semibold text-[#161514]">
                        {(order.totalAmount || 0).toLocaleString('vi-VN')}₫
                      </td>
                      <td className="p-3.5">
                        <span className="px-2.5 py-0.5 border border-[#E5E0D8] bg-[#FAF8F5] text-[10px] font-semibold uppercase text-[#161514]">
                          {order.paymentMethod}
                        </span>
                      </td>
                      <td className="p-3.5 text-[#6B655D]">
                        {new Date(order.createdAt).toLocaleDateString('vi-VN')}
                      </td>
                      <td className="p-3.5">
                        <select
                          value={currentStatus}
                          onChange={(e) => handleStatusChange(order.id, e.target.value)}
                          className={`px-2.5 py-1 text-[11px] font-semibold border cursor-pointer focus:outline-none ${getStatusClassName(currentStatus)}`}
                        >
                          <option value="pending">Chờ xác nhận</option>
                          <option value="confirmed">Đã xác nhận</option>
                          <option value="processing">Đang đóng gói</option>
                          <option value="shipping">Đang giao hàng</option>
                          <option value="delivered">Đã giao hàng</option>
                          <option value="cancelled">Đã hủy</option>
                        </select>
                      </td>
                      <td className="p-3.5 text-right">
                        <button
                          type="button"
                          onClick={() => openOrderModal(order)}
                          className="p-1.5 text-[#8C8476] hover:text-[#161514] transition-colors cursor-pointer"
                          title="Xem chi tiết & cập nhật đơn hàng"
                        >
                          <Eye className="w-4 h-4" />
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {totalPages > 1 && (
          <div className="p-4 border-t border-[#E5E0D8] bg-[#FAF8F5] flex items-center justify-between text-xs">
            <span className="text-[#6B655D]">
              Trang <strong className="text-[#161514]">{page + 1}</strong> /{' '}
              <strong className="text-[#161514]">{totalPages}</strong>
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={page <= 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                className="inline-flex items-center gap-1 px-3 py-1.5 border border-[#D8D2C5] bg-white text-[#161514] disabled:opacity-40 cursor-pointer"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
                <span>Trước</span>
              </button>
              <button
                type="button"
                disabled={page >= totalPages - 1}
                onClick={() => setPage((p) => p + 1)}
                className="inline-flex items-center gap-1 px-3 py-1.5 border border-[#D8D2C5] bg-white text-[#161514] disabled:opacity-40 cursor-pointer"
              >
                <span>Sau</span>
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Detail Modal */}
      <dialog
        ref={detailDialogRef}
        {...{ closedby: 'any' }}
        aria-labelledby="admin-order-detail-title"
        onClose={(e) => {
          if (e.target === detailDialogRef.current) {
            setSelectedOrder(null);
          }
        }}
        onCancel={(e) => {
          if (previewItem || document.querySelector('[data-image-lightbox-open="true"]')) {
            e.preventDefault();
          }
        }}
        onClick={handleBackdropClick}
        className="m-auto w-[min(92vw,580px)] bg-[#FAF8F5] p-0 text-[#161514] border border-[#E5E0D8] shadow-2xl backdrop:bg-[#161514]/70 backdrop:backdrop-blur-xs"
      >
        {selectedOrder && (
          <div className="p-6 max-h-[88vh] overflow-y-auto">
            <div className="flex items-center justify-between pb-3 border-b border-[#E5E0D8]">
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-[#C05A39]">
                  THÔNG TIN &amp; ĐIỀU PHỐI ĐƠN HÀNG
                </p>
                <h3
                  id="admin-order-detail-title"
                  className="font-serif-luxury text-xl font-normal text-[#161514]"
                >
                  Mã đơn #{selectedOrder.orderNumber || selectedOrder.id}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setSelectedOrder(null)}
                aria-label="Đóng chi tiết đơn hàng"
                className="p-1 text-[#8C8476] hover:text-[#161514] cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="py-4 space-y-2.5 text-xs text-[#6B655D]">
              <p>
                Người nhận:{' '}
                <strong className="text-[#161514]">{selectedOrder.customer?.fullName}</strong> (
                {selectedOrder.customer?.phone})
              </p>
              <p>Email: {selectedOrder.customer?.email || 'Chưa cung cấp'}</p>
              <p>Địa chỉ giao hàng: {selectedOrder.customer?.address}</p>
              <p>
                Phương thức giao hàng:{' '}
                {selectedOrder.shippingMethod === 'express'
                  ? 'Giao nhanh nội thành 24h'
                  : 'Giao hàng tiêu chuẩn (2–4 ngày)'}
              </p>
              {selectedOrder.notes && <p>Ghi chú: {selectedOrder.notes}</p>}

              <div className="pt-3 mt-3 border-t border-[#E5E0D8]">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-[#161514] mb-2">
                  Danh sách sản phẩm
                </p>
                <div className="divide-y divide-[#E5E0D8] bg-white border border-[#E5E0D8] px-3">
                  {selectedOrder.items?.map((item) => (
                    <div key={item.id} className="flex items-center justify-between gap-3 py-2.5">
                      <div className="flex items-center gap-3 min-w-0">
                        <button
                          type="button"
                          onClick={() =>
                            setPreviewItem({
                              imageUrl: resolveImageUrl(item.image),
                              title: item.name,
                            })
                          }
                          title="Nhấn để phóng to ảnh"
                          className="w-12 h-14 bg-[#F3EFE6] border border-[#E5E0D8] shrink-0 overflow-hidden cursor-zoom-in block"
                        >
                          <img
                            src={resolveImageUrl(item.image)}
                            alt={item.name}
                            className="w-full h-full object-cover"
                            onError={(e) => {
                              e.currentTarget.onerror = null;
                              e.currentTarget.src = '/samples/cloth-1.jpg';
                            }}
                          />
                        </button>
                        <span className="text-[#161514] truncate">
                          {item.name} (Size {item.size}) &times; {item.quantity}
                        </span>
                      </div>
                      <span className="font-semibold text-[#161514] shrink-0">
                        {((item.price || item.rawPrice || 0) * item.quantity).toLocaleString('vi-VN')}₫
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="pt-3 border-t border-[#E5E0D8] flex justify-between items-baseline text-[#161514]">
                <span className="text-xs font-semibold uppercase tracking-wider">Tổng giá trị đơn</span>
                <span className="font-serif-luxury text-xl">
                  {(selectedOrder.totalAmount || 0).toLocaleString('vi-VN')}₫
                </span>
              </div>

              {/* Fulfillment Edit Form */}
              <form onSubmit={handleSaveOrderDetails} className="pt-4 mt-3 border-t border-[#E5E0D8] space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[10.5px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1">
                      Trạng thái đơn hàng
                    </label>
                    <select
                      value={modalDraft.orderStatus}
                      onChange={(e) => setModalDraft((d) => ({ ...d, orderStatus: e.target.value }))}
                      className="w-full px-3 py-2 bg-white border border-[#D8D2C5] text-xs text-[#161514]"
                    >
                      <option value="pending">Chờ xác nhận</option>
                      <option value="confirmed">Đã xác nhận</option>
                      <option value="processing">Đang đóng gói</option>
                      <option value="shipping">Đang giao hàng</option>
                      <option value="delivered">Đã giao hàng</option>
                      <option value="cancelled">Đã hủy</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-[10.5px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1">
                      Trạng thái thanh toán
                    </label>
                    <select
                      value={modalDraft.paymentStatus}
                      onChange={(e) => setModalDraft((d) => ({ ...d, paymentStatus: e.target.value }))}
                      className="w-full px-3 py-2 bg-white border border-[#D8D2C5] text-xs text-[#161514]"
                    >
                      <option value="pending">Chưa thanh toán (PENDING)</option>
                      <option value="paid">Đã thanh toán (PAID)</option>
                      <option value="failed">Thất bại (FAILED)</option>
                      <option value="refunded">Đã hoàn tiền (REFUNDED)</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label className="block text-[10.5px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1">
                    Mã vận đơn (Tracking Number)
                  </label>
                  <input
                    type="text"
                    value={modalDraft.trackingNumber}
                    onChange={(e) => setModalDraft((d) => ({ ...d, trackingNumber: e.target.value }))}
                    placeholder="Ví dụ: GHTK-2026-8812"
                    className="w-full px-3 py-2 bg-white border border-[#D8D2C5] text-xs text-[#161514] focus:outline-none focus:border-[#161514]"
                  />
                </div>

                {modalError && (
                  <p className="text-xs text-[#C05A39] border border-[#C05A39]/30 bg-[#C05A39]/10 px-3 py-2">
                    {modalError}
                  </p>
                )}

                <div className="pt-2 flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setSelectedOrder(null)}
                    className="px-4 py-2 border border-[#D8D2C5] bg-white text-[#161514] text-xs font-semibold uppercase tracking-wider cursor-pointer"
                  >
                    Đóng
                  </button>
                  <button
                    type="submit"
                    disabled={savingModal}
                    className="px-5 py-2 bg-[#161514] hover:bg-[#2A2725] text-[#FAF8F5] text-xs font-semibold uppercase tracking-wider cursor-pointer disabled:opacity-50"
                  >
                    {savingModal ? 'Đang cập nhật...' : 'Lưu cập nhật'}
                  </button>
                </div>
              </form>
            </div>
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

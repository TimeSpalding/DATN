import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import {
  ShieldCheck,
  CreditCard,
  Truck,
  Lock,
  ArrowRight,
  QrCode,
  AlertCircle,
} from 'lucide-react';
import { useCart } from '../contexts/CartContext';
import { useAuth } from '../contexts/AuthContext';
import { orderService } from '../services/orderService';
import { extractApiErrorMessage } from '../services/apiClient';
import { ImagePreviewModal } from '../components/common/ImagePreviewModal';
import { resolveImageUrl } from '../utils/imageUrl';

export default function Checkout() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const {
    cartItems,
    subtotal,
    getShippingFee,
    discountAmount,
    appliedCoupon,
    clearCart,
    showToast,
  } = useCart();

  const [formData, setFormData] = useState({
    fullName: user?.fullName || 'Nguyễn Văn An',
    phone: '0912345678',
    email: user?.email || 'an.nguyen@example.com',
    city: 'Hà Nội',
    district: 'Quận Hoàn Kiếm',
    address: 'Số 18, Phố Nguyễn Du, Phường Hàng Bài',
    notes: 'Giao trong giờ hành chính, gọi trước khi đến',
  });

  const [shippingMethod, setShippingMethod] = useState('standard');
  const [paymentMethod, setPaymentMethod] = useState('COD'); // COD | BANK_TRANSFER | VNPAY
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [formErrors, setFormErrors] = useState({});
  const [submitError, setSubmitError] = useState('');
  const [previewItem, setPreviewItem] = useState(null);

  if (cartItems.length === 0) {
    return (
      <div className="w-full max-w-xl mx-auto px-4 py-28 text-center bg-[#FAF8F5]">
        <p className="text-[10px] font-semibold tracking-[0.25em] text-[#C05A39] uppercase mb-2">
          GRAND ATELIER &bull; ĐẶT HÀNG
        </p>
        <h2 className="font-serif-luxury text-3xl font-normal text-[#161514]">
          Giỏ Hàng Đang Trống
        </h2>
        <p className="text-xs text-[#6B655D] mt-2 max-w-sm mx-auto leading-relaxed">
          Chưa có sản phẩm nào trong túi đồ. Vui lòng chọn sản phẩm trong bộ sưu tập trước khi tiến hành đặt hàng.
        </p>
        <Link
          to="/catalog"
          className="mt-8 inline-flex items-center gap-2 px-8 py-3.5 bg-[#161514] hover:bg-[#2A2725] text-[#FAF8F5] text-xs font-medium tracking-[0.2em] uppercase transition-all"
        >
          <span>Xem Bộ Sưu Tập</span>
          <ArrowRight className="w-3.5 h-3.5 stroke-[1.5]" />
        </Link>
      </div>
    );
  }

  const handleInputChange = (e) => {
    const { name, value } = e.target;
    setFormData((prev) => ({ ...prev, [name]: value }));
    if (formErrors[name]) {
      setFormErrors((prev) => ({ ...prev, [name]: '' }));
    }
  };

  const validateForm = () => {
    const errors = {};
    if (!formData.fullName.trim()) errors.fullName = 'Vui lòng nhập họ và tên người nhận';
    if (!formData.phone.trim()) errors.phone = 'Vui lòng nhập số điện thoại liên hệ';
    if (!formData.address.trim()) errors.address = 'Vui lòng nhập địa chỉ nhận hàng';
    setFormErrors(errors);
    return Object.keys(errors).length === 0;
  };

  const standardShippingFee = getShippingFee('standard');
  const expressShippingFee = getShippingFee('express');
  const activeShippingFee = getShippingFee(shippingMethod);
  const finalTotal = Math.max(0, subtotal - discountAmount + activeShippingFee);

  const handlePlaceOrder = async (e) => {
    e.preventDefault();
    if (!validateForm()) return;

    setSubmitError('');
    setIsSubmitting(true);
    try {
      const result = await orderService.createOrder({
        customer: formData,
        items: cartItems,
        shippingMethod,
        paymentMethod,
        couponCode: appliedCoupon?.code || null,
        clearCart: true,
        notes: formData.notes,
      });

      if (result?.success && result?.data) {
        await clearCart({ skipServerSync: true });
        showToast('Đặt hàng thành công. Cửa hàng sẽ sớm liên hệ xác nhận đơn.');
        navigate(`/order-success/${result.data.orderNumber}`, { state: { order: result.data } });
      }
    } catch (err) {
      console.error('Order error', err);
      const errMessage = extractApiErrorMessage(err, 'Có lỗi xảy ra khi tạo đơn hàng, vui lòng thử lại');
      setSubmitError(errMessage);
      showToast(errMessage, 'error');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="w-full max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12">
      {/* Title Header */}
      <div className="mb-10 pb-6 border-b border-[#E5E0D8]">
        <p className="text-[10px] font-semibold tracking-[0.25em] text-[#C05A39] uppercase mb-1.5">
          GRAND ATELIER &bull; THANH TOÁN ĐƠN HÀNG
        </p>
        <h1 className="font-serif-luxury text-3xl sm:text-4xl font-normal text-[#161514] tracking-wide">
          Hoàn Tất Đơn Hàng &amp; Giao Nhận
        </h1>
        <p className="text-xs text-[#6B655D] mt-2 max-w-xl leading-relaxed">
          Vui lòng kiểm tra thông tin người nhận và chọn phương thức vận chuyển, thanh toán phù hợp trước khi xác nhận đặt hàng.
        </p>
      </div>

      <form onSubmit={handlePlaceOrder} className="grid grid-cols-1 lg:grid-cols-12 gap-10 items-start">
        {/* Left Column (Inputs): 7 cols */}
        <div className="lg:col-span-7 space-y-8">
          
          {/* I. Thông tin người nhận */}
          <div className="p-7 bg-[#FAF8F5] border border-[#E5E0D8]">
            <div className="flex items-center gap-3 pb-4 mb-6 border-b border-[#E5E0D8]">
              <span className="font-serif-luxury text-sm font-semibold text-[#C05A39]">I.</span>
              <h2 className="text-xs font-semibold uppercase tracking-[0.2em] text-[#161514]">
                Thông Tin Giao Hàng &amp; Người Nhận
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Họ và tên người nhận *
                </label>
                <input
                  type="text"
                  name="fullName"
                  value={formData.fullName}
                  onChange={handleInputChange}
                  className={`w-full px-4 py-2.5 bg-[#FAF8F5] border text-xs text-[#161514] placeholder-[#8C8476] focus:outline-none ${
                    formErrors.fullName ? 'border-[#C05A39]' : 'border-[#D8D2C5] focus:border-[#161514]'
                  }`}
                  placeholder="Ví dụ: Nguyễn Văn An"
                />
                {formErrors.fullName && <p className="text-[10px] text-[#C05A39] mt-1">{formErrors.fullName}</p>}
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Số điện thoại liên hệ *
                </label>
                <input
                  type="tel"
                  name="phone"
                  value={formData.phone}
                  onChange={handleInputChange}
                  className={`w-full px-4 py-2.5 bg-[#FAF8F5] border text-xs text-[#161514] placeholder-[#8C8476] focus:outline-none ${
                    formErrors.phone ? 'border-[#C05A39]' : 'border-[#D8D2C5] focus:border-[#161514]'
                  }`}
                  placeholder="Ví dụ: 0912345678"
                />
                {formErrors.phone && <p className="text-[10px] text-[#C05A39] mt-1">{formErrors.phone}</p>}
              </div>

              <div className="sm:col-span-2">
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Địa chỉ email (Nhận xác nhận đơn hàng)
                </label>
                <input
                  type="email"
                  name="email"
                  value={formData.email}
                  onChange={handleInputChange}
                  className="w-full px-4 py-2.5 bg-[#FAF8F5] border border-[#D8D2C5] text-xs text-[#161514] placeholder-[#8C8476] focus:outline-none focus:border-[#161514]"
                  placeholder="Ví dụ: client@domain.com"
                />
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Tỉnh / Thành phố
                </label>
                <input
                  type="text"
                  name="city"
                  value={formData.city}
                  onChange={handleInputChange}
                  className="w-full px-4 py-2.5 bg-[#FAF8F5] border border-[#D8D2C5] text-xs text-[#161514] focus:outline-none focus:border-[#161514]"
                />
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Quận / Huyện
                </label>
                <input
                  type="text"
                  name="district"
                  value={formData.district}
                  onChange={handleInputChange}
                  className="w-full px-4 py-2.5 bg-[#FAF8F5] border border-[#D8D2C5] text-xs text-[#161514] focus:outline-none focus:border-[#161514]"
                />
              </div>

              <div className="sm:col-span-2">
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Địa chỉ chi tiết (Số nhà, tòa nhà, phường/xã) *
                </label>
                <input
                  type="text"
                  name="address"
                  value={formData.address}
                  onChange={handleInputChange}
                  className={`w-full px-4 py-2.5 bg-[#FAF8F5] border text-xs text-[#161514] placeholder-[#8C8476] focus:outline-none ${
                    formErrors.address ? 'border-[#C05A39]' : 'border-[#D8D2C5] focus:border-[#161514]'
                  }`}
                  placeholder="Ví dụ: Số 18 Nguyễn Du, Phường Hàng Bài"
                />
                {formErrors.address && <p className="text-[10px] text-[#C05A39] mt-1">{formErrors.address}</p>}
              </div>

              <div className="sm:col-span-2">
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Ghi chú giao hàng (Tùy chọn)
                </label>
                <textarea
                  name="notes"
                  value={formData.notes}
                  onChange={handleInputChange}
                  rows={2}
                  className="w-full px-4 py-2 bg-[#FAF8F5] border border-[#D8D2C5] text-xs text-[#161514] placeholder-[#8C8476] focus:outline-none focus:border-[#161514] resize-none"
                  placeholder="Ví dụ: Giao giờ hành chính, gọi điện trước khi giao hàng..."
                />
              </div>
            </div>
          </div>

          {/* II. Phương thức giao nhận */}
          <div className="p-7 bg-[#FAF8F5] border border-[#E5E0D8]">
            <div className="flex items-center gap-3 pb-4 mb-6 border-b border-[#E5E0D8]">
              <span className="font-serif-luxury text-sm font-semibold text-[#C05A39]">II.</span>
              <h2 className="text-xs font-semibold uppercase tracking-[0.2em] text-[#161514]">
                Phương Thức Vận Chuyển
              </h2>
            </div>

            <div className="space-y-3">
              <label
                className={`p-4 border flex items-center justify-between cursor-pointer transition-all ${
                  shippingMethod === 'standard' ? 'border-[#161514] bg-[#F3EFE6]' : 'border-[#E5E0D8] hover:border-[#D8D2C5]'
                }`}
              >
                <div className="flex items-center gap-3">
                  <input
                    type="radio"
                    name="shipping"
                    value="standard"
                    checked={shippingMethod === 'standard'}
                    onChange={() => setShippingMethod('standard')}
                    className="accent-[#161514]"
                  />
                  <div>
                    <p className="text-xs font-medium text-[#161514]">Giao hàng tiêu chuẩn (2 - 3 ngày làm việc)</p>
                    <p className="text-[11px] text-[#8C8476]">Đóng gói hộp cứng kèm túi vải bảo quản trang phục</p>
                  </div>
                </div>
                <span className="text-xs font-semibold text-[#161514]">
                  {standardShippingFee === 0 ? <span className="text-[#C05A39]">Miễn phí</span> : `${standardShippingFee.toLocaleString('vi-VN')}₫`}
                </span>
              </label>

              <label
                className={`p-4 border flex items-center justify-between cursor-pointer transition-all ${
                  shippingMethod === 'express' ? 'border-[#161514] bg-[#F3EFE6]' : 'border-[#E5E0D8] hover:border-[#D8D2C5]'
                }`}
              >
                <div className="flex items-center gap-3">
                  <input
                    type="radio"
                    name="shipping"
                    value="express"
                    checked={shippingMethod === 'express'}
                    onChange={() => setShippingMethod('express')}
                    className="accent-[#161514]"
                  />
                  <div>
                    <p className="text-xs font-medium text-[#161514]">Giao hàng nhanh trong 24 giờ</p>
                    <p className="text-[11px] text-[#8C8476]">Hỗ trợ hẹn khung giờ nhận hàng nội thành</p>
                  </div>
                </div>
                <span className="text-xs font-semibold text-[#161514]">
                  {expressShippingFee.toLocaleString('vi-VN')}₫
                </span>
              </label>
            </div>
          </div>

          {/* III. Phương thức thanh toán */}
          <div className="p-7 bg-[#FAF8F5] border border-[#E5E0D8]">
            <div className="flex items-center gap-3 pb-4 mb-6 border-b border-[#E5E0D8]">
              <span className="font-serif-luxury text-sm font-semibold text-[#C05A39]">III.</span>
              <h2 className="text-xs font-semibold uppercase tracking-[0.2em] text-[#161514]">
                Phương Thức Thanh Toán
              </h2>
            </div>

            <div className="space-y-3">
              {/* COD */}
              <label
                className={`p-4 border flex items-center justify-between cursor-pointer transition-all ${
                  paymentMethod === 'COD' ? 'border-[#161514] bg-[#F3EFE6]' : 'border-[#E5E0D8] hover:border-[#D8D2C5]'
                }`}
              >
                <div className="flex items-center gap-3">
                  <input
                    type="radio"
                    name="payment"
                    value="COD"
                    checked={paymentMethod === 'COD'}
                    onChange={() => setPaymentMethod('COD')}
                    className="accent-[#161514]"
                  />
                  <div>
                    <p className="text-xs font-medium text-[#161514]">Thanh toán khi nhận hàng (COD)</p>
                    <p className="text-[11px] text-[#8C8476]">Kiểm tra sản phẩm trước khi thanh toán cho nhân viên giao hàng</p>
                  </div>
                </div>
                <Truck className="w-4 h-4 text-[#8C8476] stroke-[1.5]" />
              </label>

              {/* VietQR Bank Transfer */}
              <label
                className={`p-4 border flex flex-col cursor-pointer transition-all ${
                  paymentMethod === 'BANK_TRANSFER' ? 'border-[#161514] bg-[#F3EFE6]' : 'border-[#E5E0D8] hover:border-[#D8D2C5]'
                }`}
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-3">
                    <input
                      type="radio"
                      name="payment"
                      value="BANK_TRANSFER"
                      checked={paymentMethod === 'BANK_TRANSFER'}
                      onChange={() => setPaymentMethod('BANK_TRANSFER')}
                      className="accent-[#161514]"
                    />
                    <div>
                      <p className="text-xs font-medium text-[#161514]">Chuyển khoản ngân hàng (VietQR)</p>
                      <p className="text-[11px] text-[#8C8476]">Xác nhận thanh toán tự động qua mã QR ngân hàng</p>
                    </div>
                  </div>
                  <QrCode className="w-4 h-4 text-[#C05A39] stroke-[1.5]" />
                </div>

                {paymentMethod === 'BANK_TRANSFER' && (
                  <div className="mt-3 pt-3 border-t border-[#D8D2C5] text-[11px] text-[#6B655D] bg-[#FAF8F5] p-3 border">
                    <p className="font-semibold text-[#161514]">Ngân hàng: TMCP Ngoại Thương Việt Nam (Vietcombank)</p>
                    <p>Số tài khoản: <strong className="text-[#161514]">0011004899999</strong></p>
                    <p>Chủ tài khoản: <strong className="text-[#161514]">GRAND ATELIER CENTRAL CO., LTD</strong></p>
                    <p>Nội dung: <strong className="text-[#C05A39]">ATELIER [Số điện thoại người nhận]</strong></p>
                  </div>
                )}
              </label>

              {/* VNPAY */}
              <label
                className={`p-4 border flex items-center justify-between cursor-pointer transition-all ${
                  paymentMethod === 'VNPAY' ? 'border-[#161514] bg-[#F3EFE6]' : 'border-[#E5E0D8] hover:border-[#D8D2C5]'
                }`}
              >
                <div className="flex items-center gap-3">
                  <input
                    type="radio"
                    name="payment"
                    value="VNPAY"
                    checked={paymentMethod === 'VNPAY'}
                    onChange={() => setPaymentMethod('VNPAY')}
                    className="accent-[#161514]"
                  />
                  <div>
                    <p className="text-xs font-medium text-[#161514]">Thẻ quốc tế &amp; Cổng VNPAY-QR</p>
                    <p className="text-[11px] text-[#8C8476]">Chấp nhận thẻ Visa, Mastercard, JCB và ứng dụng ngân hàng</p>
                  </div>
                </div>
                <CreditCard className="w-4 h-4 text-[#C05A39] stroke-[1.5]" />
              </label>
            </div>
          </div>
        </div>

        {/* Right Column (Order Summary): 5 cols */}
        <div className="lg:col-span-5 sticky top-24">
          <div className="p-7 bg-[#FAF8F5] border border-[#E5E0D8] flex flex-col gap-4">
            <div className="pb-3 border-b border-[#E5E0D8] flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-[0.2em] text-[#161514]">
                Tóm Tắt Đơn Hàng
              </h3>
              <span className="text-[10px] text-[#8C8476] tracking-wider uppercase">
                {cartItems.length} sản phẩm
              </span>
            </div>

            {/* Items mini list */}
            <div className="divide-y divide-[#E5E0D8] max-h-72 overflow-y-auto pr-1">
              {cartItems.map((item) => {
                const prod = item.product || item;
                const unitPrice = prod.rawPrice || item.rawPrice || 0;
                const itemSize = item.size || item.selectedSize || 'M';
                const itemColor = item.color || item.selectedColor || 'Tiêu chuẩn';

                return (
                  <div key={item.id || item.cartItemId} className="py-3 flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() =>
                        setPreviewItem({
                          imageUrl: resolveImageUrl(prod.image || item.image),
                          title: prod.name || item.name,
                        })
                      }
                      title="Nhấn để phóng to ảnh"
                      className="w-12 h-16 bg-[#F3EFE6] border border-[#E5E0D8] shrink-0 overflow-hidden cursor-zoom-in block"
                    >
                      <img
                        src={resolveImageUrl(prod.image || item.image)}
                        alt={prod.name || item.name}
                        className="w-full h-full object-cover"
                        onError={(e) => {
                          e.currentTarget.onerror = null;
                          e.currentTarget.src = '/samples/cloth-1.jpg';
                        }}
                      />
                    </button>
                    <div className="flex-1 min-w-0">
                      <p className="font-serif-luxury text-sm font-normal text-[#161514] truncate">
                        {prod.name || item.name}
                      </p>
                      <p className="text-[10px] text-[#8C8476] tracking-wider uppercase mt-0.5">
                        Cỡ: {itemSize} &bull; {itemColor} &bull; SL: {item.quantity}
                      </p>
                    </div>
                    <span className="text-xs font-medium text-[#161514] tracking-wide">
                      {(unitPrice * item.quantity).toLocaleString('vi-VN')}₫
                    </span>
                  </div>
                );
              })}
            </div>

            {/* Calculations */}
            <div className="pt-4 border-t border-[#E5E0D8] space-y-2.5 text-xs text-[#6B655D]">
              <div className="flex justify-between">
                <span>Tạm tính:</span>
                <span className="font-medium text-[#161514]">{subtotal.toLocaleString('vi-VN')}₫</span>
              </div>

              {discountAmount > 0 && (
                <div className="flex justify-between text-[#C05A39]">
                  <span>Giảm giá{appliedCoupon?.code ? ` (${appliedCoupon.code})` : ''}:</span>
                  <span className="font-medium">-{discountAmount.toLocaleString('vi-VN')}₫</span>
                </div>
              )}

              <div className="flex justify-between">
                <span>Phí vận chuyển:</span>
                <span className="font-medium text-[#161514]">
                  {shippingMethod === 'express'
                    ? `${activeShippingFee.toLocaleString('vi-VN')}₫ (Giao nhanh 24h)`
                    : activeShippingFee === 0
                    ? <span className="text-[#C05A39] font-medium">Miễn phí</span>
                    : `${activeShippingFee.toLocaleString('vi-VN')}₫`}
                </span>
              </div>

              <div className="pt-3 border-t border-[#E5E0D8] flex justify-between items-baseline">
                <span className="text-xs font-semibold uppercase tracking-wider text-[#161514]">
                  Tổng thanh toán:
                </span>
                <span className="font-serif-luxury text-2xl font-normal text-[#161514]">
                  {finalTotal.toLocaleString('vi-VN')}₫
                </span>
              </div>
            </div>

            {submitError && (
              <div className="flex items-start gap-2 border border-[#C05A39]/40 bg-[#C05A39]/10 px-3.5 py-2.5 text-xs text-[#C05A39]">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{submitError}</span>
              </div>
            )}

            {/* Submit Button */}
            <button
              type="submit"
              disabled={isSubmitting}
              className="mt-3 w-full py-4 bg-[#C05A39] hover:bg-[#A64B2E] text-[#FAF8F5] text-xs font-medium tracking-[0.2em] uppercase flex items-center justify-center gap-2 transition-all cursor-pointer disabled:bg-[#D8D2C5]"
            >
              <Lock className="w-3.5 h-3.5 stroke-[1.5]" />
              <span>{isSubmitting ? 'Đang xử lý đơn hàng...' : 'Xác Nhận Đặt Hàng'}</span>
            </button>

            <div className="flex items-center justify-center gap-2 text-[10px] text-[#8C8476] tracking-wide text-center mt-1">
              <ShieldCheck className="w-3.5 h-3.5 text-[#C05A39] stroke-[1.5]" />
              <span>Thông tin thanh toán và giao nhận được bảo mật an toàn</span>
            </div>
          </div>
        </div>
      </form>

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

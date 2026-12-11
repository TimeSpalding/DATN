import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  FiShoppingBag,
  FiPackage,
  FiTrendingUp,
  FiLayers,
  FiRefreshCw,
  FiArrowRight,
  FiCheckCircle,
  FiAlertCircle,
} from "react-icons/fi";
import { Shirt } from "lucide-react";
import {
  getAdminStats,
  getAdminDashboardOverview,
} from "../../services/adminIndexingService";
import { extractApiErrorMessage } from "../../services/apiClient";

const numberFormatter = new Intl.NumberFormat("vi-VN");
const formatNumber = (value) => numberFormatter.format(Number(value ?? 0));

const ORDER_STATUS_LABELS = {
  pending: "Chờ xác nhận",
  confirmed: "Đã xác nhận",
  processing: "Đang đóng gói",
  shipping: "Đang giao hàng",
  delivered: "Đã giao hàng",
  cancelled: "Đã hủy",
};

export default function AdminDashboard() {
  const statsQuery = useQuery({
    queryKey: ["admin-dashboard-stats"],
    queryFn: async () => {
      try {
        const overview = await getAdminDashboardOverview();
        if (overview) return overview;
      } catch (err) {
        console.warn(
          "getAdminDashboardOverview failed, trying getAdminStats",
          err.message
        );
      }
      const stats = await getAdminStats();
      return {
        totalUsers: Number(stats?.totalUsers ?? 0),
        totalImages: Number(stats?.totalImages ?? 0),
        totalIndexedImages: Number(stats?.indexed ?? 0),
        pendingImages: Number(stats?.pending ?? 0),
        totalTryOnSessions: Number(stats?.totalTryOnSessions ?? 0),
        completedTryOnSessions: Number(stats?.completedTryOnSessions ?? 0),
        totalRevenue: 0,
        totalOrders: 0,
        totalProducts: 0,
        lowStockCount: 0,
        recentOrders: [],
      };
    },
    retry: false,
    refetchInterval: 30000,
  });

  const stats = statsQuery.data || {};
  const totalRevenue = Number(stats.totalRevenue ?? 0);
  const revenueDisplay =
    stats.totalRevenueFormatted || `${formatNumber(totalRevenue)}₫`;
  const totalOrderCount = Number(stats.totalOrders ?? 0);
  const totalProductCount = Number(stats.totalProducts ?? 0);
  const totalTryOnSessions = Number(stats.totalTryOnSessions ?? 0);
  const completedTryOnSessions = Number(stats.completedTryOnSessions ?? 0);
  const tryOnCompletionRate =
    totalTryOnSessions > 0
      ? Math.round((completedTryOnSessions / totalTryOnSessions) * 100)
      : 0;
  const recentOrdersList = Array.isArray(stats.recentOrders)
    ? stats.recentOrders
    : [];

  return (
    <div className="max-w-7xl mx-auto w-full space-y-8">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-end justify-between pb-6 border-b border-[#E5E0D8] gap-4">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.24em] text-[#C05A39] mb-1">
            GRAND ATELIER CENTRAL &bull; QUẢN TRỊ VẬN HÀNH
          </p>
          <h1 className="font-serif-luxury text-2xl sm:text-3xl font-normal text-[#161514] tracking-wide">
            Tổng Quan Kinh Doanh &amp; Hệ Thống
          </h1>
          <p className="text-xs text-[#6B655D] mt-1">
            Theo dõi doanh thu cửa hàng, trạng thái đơn đặt hàng, kho trang phục và chỉ mục tìm kiếm sản phẩm
          </p>
        </div>

        <button
          type="button"
          onClick={() => statsQuery.refetch()}
          className="inline-flex items-center gap-2 px-4 py-2.5 border border-[#D8D2C5] bg-white hover:border-[#161514] text-xs font-semibold uppercase tracking-wider text-[#161514] transition cursor-pointer self-start sm:self-auto"
        >
          <FiRefreshCw
            className={`size-3.5 ${statsQuery.isFetching ? "animate-spin" : ""}`}
          />
          <span>Làm mới số liệu</span>
        </button>
      </div>

      {statsQuery.isError && (
        <div className="flex items-center gap-2 border border-[#C05A39]/40 bg-[#C05A39]/10 px-4 py-3 text-xs text-[#C05A39]">
          <FiAlertCircle className="size-4 shrink-0" />
          <span>
            {extractApiErrorMessage(
              statsQuery.error,
              "Không thể tải số liệu tổng quan từ máy chủ."
            )}
          </span>
        </div>
      )}

      {/* KPI 4 Cards Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
        <div className="p-5 bg-white border border-[#E5E0D8]">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#6B655D]">
              Tổng doanh thu
            </span>
            <div className="w-8 h-8 border border-[#E5E0D8] bg-[#FAF8F5] text-[#161514] flex items-center justify-center text-xs font-semibold">
              ₫
            </div>
          </div>
          <p className="font-serif-luxury text-2xl text-[#161514] mt-3">
            {revenueDisplay}
          </p>
          <p className="text-[11px] text-emerald-700 font-medium mt-2 flex items-center gap-1">
            <FiTrendingUp className="size-3.5" />
            <span>Doanh thu ghi nhận trên hệ thống</span>
          </p>
        </div>

        <div className="p-5 bg-white border border-[#E5E0D8]">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#6B655D]">
              Đơn đặt hàng
            </span>
            <div className="w-8 h-8 border border-[#E5E0D8] bg-[#FAF8F5] text-[#161514] flex items-center justify-center">
              <FiPackage className="size-4" />
            </div>
          </div>
          <p className="font-serif-luxury text-2xl text-[#161514] mt-3">
            {formatNumber(totalOrderCount)} đơn
          </p>
          <Link
            to="/admin/orders"
            className="text-[11px] text-[#C05A39] font-semibold mt-2 inline-flex items-center gap-1 hover:underline"
          >
            <span>Quản lý đơn hàng</span>
            <FiArrowRight className="size-3" />
          </Link>
        </div>

        <div className="p-5 bg-white border border-[#E5E0D8]">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#6B655D]">
              Danh mục sản phẩm
            </span>
            <div className="w-8 h-8 border border-[#E5E0D8] bg-[#FAF8F5] text-[#161514] flex items-center justify-center">
              <FiShoppingBag className="size-4" />
            </div>
          </div>
          <p className="font-serif-luxury text-2xl text-[#161514] mt-3">
            {formatNumber(totalProductCount)} thiết kế
          </p>
          <Link
            to="/admin/products"
            className="text-[11px] text-[#C05A39] font-semibold mt-2 inline-flex items-center gap-1 hover:underline"
          >
            <span>
              {Number(stats.lowStockCount) > 0
                ? `Cảnh báo: ${formatNumber(stats.lowStockCount)} mẫu sắp hết`
                : "Quản lý kho sản phẩm"}
            </span>
            <FiArrowRight className="size-3" />
          </Link>
        </div>

        <div className="p-5 bg-white border border-[#E5E0D8]">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#6B655D]">
              Phiên thử đồ trực tuyến
            </span>
            <div className="w-8 h-8 border border-[#E5E0D8] bg-[#FAF8F5] text-[#C05A39] flex items-center justify-center">
              <Shirt className="w-4 h-4 stroke-[1.75]" />
            </div>
          </div>
          <p className="font-serif-luxury text-2xl text-[#161514] mt-3">
            {formatNumber(totalTryOnSessions)} phiên
          </p>
          <p className="text-[11px] text-[#6B655D] mt-2">
            Hoàn tất {formatNumber(completedTryOnSessions)} phiên ({tryOnCompletionRate}%)
          </p>
        </div>
      </div>

      {/* Search Index Status */}
      <div className="p-6 bg-white border border-[#E5E0D8] space-y-4">
        <div className="flex items-center justify-between pb-3 border-b border-[#E5E0D8]">
          <div className="flex items-center gap-2">
            <FiLayers className="size-4 text-[#C05A39]" />
            <h2 className="text-xs font-semibold uppercase tracking-[0.18em] text-[#161514]">
              Trạng Thái Chỉ Mục Tìm Kiếm Sản Phẩm
            </h2>
          </div>
          <Link
            to="/admin/indexing"
            className="text-xs font-semibold text-[#C05A39] hover:underline flex items-center gap-1"
          >
            <span>Quản lý đồng bộ</span>
            <FiArrowRight className="size-3" />
          </Link>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          <div className="p-4 bg-[#FAF8F5] border border-[#E5E0D8]">
            <p className="text-[11px] font-medium text-[#6B655D]">
              Ảnh đã lập chỉ mục
            </p>
            <p className="font-serif-luxury text-2xl text-[#161514] mt-1">
              {formatNumber(stats.totalIndexedImages ?? stats.indexed ?? 0)}
            </p>
          </div>
          <div className="p-4 bg-[#FAF8F5] border border-[#E5E0D8]">
            <p className="text-[11px] font-medium text-[#6B655D]">
              Tổng ảnh lưu trữ
            </p>
            <p className="font-serif-luxury text-2xl text-[#161514] mt-1">
              {formatNumber(stats.totalImages ?? 0)}
            </p>
          </div>
          <div className="p-4 bg-[#FAF8F5] border border-[#E5E0D8]">
            <p className="text-[11px] font-medium text-[#6B655D]">
              Tài khoản thành viên
            </p>
            <p className="font-serif-luxury text-2xl text-[#161514] mt-1">
              {formatNumber(stats.totalUsers ?? 0)}
            </p>
          </div>
          <div className="p-4 bg-[#FAF8F5] border border-[#E5E0D8]">
            <p className="text-[11px] font-medium text-[#6B655D]">
              Trạng thái dịch vụ
            </p>
            <p
              className={`text-xs font-semibold mt-2.5 flex items-center gap-1.5 ${
                statsQuery.isError ? "text-[#C05A39]" : "text-emerald-700"
              }`}
            >
              {statsQuery.isError ? (
                <>
                  <FiAlertCircle className="size-3.5" />
                  <span>Cần kiểm tra kết nối</span>
                </>
              ) : (
                <>
                  <FiCheckCircle className="size-3.5" />
                  <span>Hoạt động ổn định</span>
                </>
              )}
            </p>
          </div>
        </div>
      </div>

      {/* Recent Orders Preview */}
      <div className="p-6 bg-white border border-[#E5E0D8] space-y-4">
        <div className="flex items-center justify-between pb-3 border-b border-[#E5E0D8]">
          <h2 className="text-xs font-semibold uppercase tracking-[0.18em] text-[#161514]">
            Đơn Đặt Hàng Gần Đây
          </h2>
          <Link
            to="/admin/orders"
            className="text-xs font-semibold text-[#C05A39] hover:underline flex items-center gap-1"
          >
            <span>Xem toàn bộ đơn hàng</span>
            <FiArrowRight className="size-3" />
          </Link>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[#E5E0D8] text-[#8C8476] font-semibold uppercase tracking-wider text-[10.5px]">
                <th className="py-2.5">Mã đơn</th>
                <th className="py-2.5">Khách hàng</th>
                <th className="py-2.5">Tổng giá trị</th>
                <th className="py-2.5">Thanh toán</th>
                <th className="py-2.5">Trạng thái</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5E0D8] text-[#2A2724]">
              {recentOrdersList.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-[#8C8476]">
                    Chưa có đơn đặt hàng gần đây.
                  </td>
                </tr>
              ) : (
                recentOrdersList.slice(0, 5).map((o) => {
                  const rawStatus = String(
                    o.orderStatus || o.status || "pending"
                  ).toLowerCase();
                  return (
                    <tr key={o.id || o.orderNumber}>
                      <td className="py-3 font-mono font-semibold text-[#161514]">
                        {o.orderNumber || o.id}
                      </td>
                      <td className="py-3 font-medium text-[#161514]">
                        {o.customer?.fullName || "Khách vãng lai"}
                      </td>
                      <td className="py-3 font-semibold text-[#161514]">
                        {typeof o.totalAmount === "number"
                          ? `${o.totalAmount.toLocaleString("vi-VN")}₫`
                          : o.totalAmount}
                      </td>
                      <td className="py-3 uppercase text-[#6B655D]">
                        {o.paymentMethod || "COD"}
                      </td>
                      <td className="py-3">
                        <span className="px-2.5 py-1 border border-[#E5E0D8] bg-[#FAF8F5] text-[10.5px] font-semibold text-[#161514] uppercase tracking-wider">
                          {ORDER_STATUS_LABELS[rawStatus] || rawStatus}
                        </span>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

import {
  getAdminUsers,
  updateAdminUserStatus,
  updateAdminUserRole,
} from "../../services/adminUserService";
import { extractApiErrorMessage } from "../../services/apiClient";
import { keepPreviousData, useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { FiChevronLeft, FiChevronRight, FiAlertCircle, FiCheckCircle, FiX } from "react-icons/fi";

const PAGE_SIZE = 20;

export const AdminUser = () => {
  const [page, setPage] = useState(0);
  const [feedback, setFeedback] = useState(null);
  const queryClient = useQueryClient();

  const dataUser = useQuery({
    queryKey: ["admin-user", page],
    retry: false,
    queryFn: () =>
      getAdminUsers({
        page,
        size: PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  });

  const statusMutation = useMutation({
    mutationFn: ({ userId, status }) => updateAdminUserStatus(userId, status),
    onSuccess: (_data, { status }) => {
      setFeedback({
        type: "success",
        text: `Đã cập nhật trạng thái tài khoản sang ${status === "ACTIVE" ? "Hoạt động" : "Tạm khóa"}.`,
      });
      queryClient.invalidateQueries({ queryKey: ["admin-user"] });
    },
    onError: (err) => {
      setFeedback({
        type: "error",
        text: extractApiErrorMessage(err, "Không thể cập nhật trạng thái tài khoản."),
      });
    },
  });

  const roleMutation = useMutation({
    mutationFn: ({ userId, role }) => updateAdminUserRole(userId, role),
    onSuccess: (_data, { role }) => {
      setFeedback({
        type: "success",
        text: `Đã chuyển phân quyền tài khoản sang ${role}.`,
      });
      queryClient.invalidateQueries({ queryKey: ["admin-user"] });
    },
    onError: (err) => {
      setFeedback({
        type: "error",
        text: extractApiErrorMessage(err, "Không thể cập nhật phân quyền tài khoản."),
      });
    },
  });

  const listUser = dataUser.data?.content || [];
  const totalPages = dataUser.data?.totalPages || 1;
  const totalElements = dataUser.data?.totalElements ?? 0;

  const formatDate = (dateString) => {
    if (!dateString) return "--";
    const safeDateString = dateString.endsWith("Z") ? dateString : `${dateString}Z`;
    const date = new Date(safeDateString);
    return (
      date.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" }) +
      " " +
      date.toLocaleDateString("vi-VN")
    );
  };

  const handleToggleStatus = (user) => {
    const nextStatus = user.status === "ACTIVE" ? "BLOCKED" : "ACTIVE";
    if (
      window.confirm(
        `Xác nhận ${nextStatus === "BLOCKED" ? "khóa" : "kích hoạt lại"} tài khoản ${user.username}?`
      )
    ) {
      setFeedback(null);
      statusMutation.mutate({ userId: user.id, status: nextStatus });
    }
  };

  const handleToggleRole = (user) => {
    const nextRole = user.role === "ADMIN" ? "USER" : "ADMIN";
    if (
      window.confirm(
        `Xác nhận chuyển phân quyền của tài khoản ${user.username} sang ${nextRole}?`
      )
    ) {
      setFeedback(null);
      roleMutation.mutate({ userId: user.id, role: nextRole });
    }
  };

  const isMutating = statusMutation.isPending || roleMutation.isPending;

  return (
    <div className="max-w-7xl mx-auto w-full space-y-6">
      <div className="flex flex-col gap-4 pb-6 border-b border-[#E5E0D8] sm:flex-row sm:justify-between sm:items-end">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[0.24em] text-[#C05A39] mb-1">
            PHÂN QUYỀN &amp; BẢO MẬT
          </p>
          <h1 className="font-serif-luxury text-2xl sm:text-3xl font-normal text-[#161514]">
            Quản Lý Tài Khoản Thành Viên
          </h1>
          <p className="text-xs text-[#6B655D] mt-1">
            Theo dõi danh sách tài khoản đăng ký, trạng thái hoạt động và phân quyền quản trị
          </p>
        </div>
        <span className="w-fit bg-white border border-[#E5E0D8] text-[#6B655D] text-xs px-3.5 py-2">
          Tổng số: <strong className="text-[#161514]">{totalElements}</strong> tài khoản
        </span>
      </div>

      {feedback && (
        <div
          className={`flex items-center justify-between gap-3 border px-4 py-3 text-xs ${
            feedback.type === "error"
              ? "border-[#C05A39]/40 bg-[#C05A39]/10 text-[#C05A39]"
              : "border-emerald-300 bg-emerald-50 text-emerald-800"
          }`}
        >
          <div className="flex items-center gap-2">
            {feedback.type === "error" ? (
              <FiAlertCircle className="size-4 shrink-0" />
            ) : (
              <FiCheckCircle className="size-4 shrink-0" />
            )}
            <span>{feedback.text}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="p-0.5 opacity-70 hover:opacity-100 cursor-pointer"
            aria-label="Đóng thông báo"
          >
            <FiX className="size-3.5" />
          </button>
        </div>
      )}

      {dataUser.isError && (
        <div className="flex items-center gap-2 border border-[#C05A39]/40 bg-[#C05A39]/10 px-4 py-3 text-xs text-[#C05A39]">
          <FiAlertCircle className="size-4 shrink-0" />
          <span>
            {extractApiErrorMessage(
              dataUser.error,
              "Không thể tải danh sách tài khoản thành viên từ máy chủ."
            )}
          </span>
        </div>
      )}

      <div className="overflow-x-auto bg-white border border-[#E5E0D8]">
        <table className="w-full text-xs text-left text-[#2A2724] whitespace-nowrap border-collapse">
          <thead className="text-[10.5px] text-[#6B655D] font-semibold uppercase tracking-wider bg-[#FAF8F5] border-b border-[#E5E0D8]">
            <tr>
              <th scope="col" className="px-4 py-3.5">Mã ID</th>
              <th scope="col" className="px-4 py-3.5">Tên đăng nhập</th>
              <th scope="col" className="px-4 py-3.5">Địa chỉ Email</th>
              <th scope="col" className="px-4 py-3.5">Phân quyền</th>
              <th scope="col" className="px-4 py-3.5">Trạng thái</th>
              <th scope="col" className="px-4 py-3.5">Ngày đăng ký</th>
              <th scope="col" className="px-4 py-3.5 text-right">Thao tác</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#E5E0D8]">
            {dataUser.isLoading ? (
              <tr>
                <td colSpan="7" className="px-6 py-10 text-center text-[#8C8476]">
                  Đang tải danh sách tài khoản...
                </td>
              </tr>
            ) : dataUser.isError ? (
              <tr>
                <td colSpan="7" className="px-6 py-10 text-center text-[#C05A39]">
                  Lỗi tải dữ liệu tài khoản.
                </td>
              </tr>
            ) : listUser.length === 0 ? (
              <tr>
                <td colSpan="7" className="px-6 py-10 text-center text-[#8C8476]">
                  Chưa có dữ liệu tài khoản thành viên.
                </td>
              </tr>
            ) : (
              listUser.map((user) => (
                <tr key={user.id} className="bg-white hover:bg-[#FAF8F5]/70 transition-colors">
                  <td className="px-4 py-3.5 font-mono font-semibold text-[#161514]">
                    #{user.id}
                  </td>
                  <td className="px-4 py-3.5 font-medium text-[#161514]">
                    {user.username}
                  </td>
                  <td className="px-4 py-3.5 text-[#6B655D]">{user.email}</td>
                  <td className="px-4 py-3.5">
                    <button
                      type="button"
                      disabled={isMutating}
                      onClick={() => handleToggleRole(user)}
                      title="Bấm để chuyển đổi phân quyền"
                      className={`px-2.5 py-1 text-[10.5px] font-semibold uppercase tracking-wider border cursor-pointer transition disabled:opacity-50 ${
                        user.role === "ADMIN"
                          ? "bg-[#161514] text-[#FAF8F5] border-[#161514] hover:bg-[#2A2725]"
                          : "bg-[#FAF8F5] text-[#6B655D] border-[#D8D2C5] hover:border-[#161514] hover:text-[#161514]"
                      }`}
                    >
                      {user.role === "ADMIN" ? "Quản trị viên" : "Thành viên"}
                    </button>
                  </td>
                  <td className="px-4 py-3.5">
                    <div className="flex items-center gap-2">
                      <span
                        className={`h-2 w-2 ${
                          user.status === "ACTIVE" ? "bg-emerald-600" : "bg-rose-600"
                        }`}
                      />
                      <span
                        className={`font-medium ${
                          user.status === "ACTIVE" ? "text-emerald-800" : "text-rose-700"
                        }`}
                      >
                        {user.status === "ACTIVE" ? "Đang hoạt động" : "Tạm khóa"}
                      </span>
                    </div>
                  </td>
                  <td className="px-4 py-3.5 text-[#6B655D]">
                    {formatDate(user.createdAt)}
                  </td>
                  <td className="px-4 py-3.5 text-right">
                    <button
                      type="button"
                      disabled={isMutating}
                      onClick={() => handleToggleStatus(user)}
                      className={`px-3 py-1 text-[10.5px] font-semibold uppercase tracking-wider border cursor-pointer transition disabled:opacity-50 ${
                        user.status === "ACTIVE"
                          ? "border-[#C05A39] text-[#C05A39] hover:bg-[#C05A39] hover:text-[#FAF8F5]"
                          : "border-emerald-700 text-emerald-800 hover:bg-emerald-700 hover:text-white"
                      }`}
                    >
                      {user.status === "ACTIVE" ? "Khóa tài khoản" : "Mở khóa"}
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between pt-2 text-xs text-[#6B655D]">
        <button
          type="button"
          onClick={() => setPage((old) => Math.max(old - 1, 0))}
          disabled={page === 0}
          className="cursor-pointer inline-flex items-center gap-1.5 px-3.5 py-2 font-semibold uppercase tracking-wider text-[#161514] bg-white border border-[#D8D2C5] hover:border-[#161514] disabled:opacity-40 disabled:cursor-not-allowed transition"
        >
          <FiChevronLeft className="size-3.5" />
          <span>Trước</span>
        </button>

        <div className="bg-white px-4 py-2 border border-[#E5E0D8]">
          Trang <strong className="text-[#161514]">{page + 1}</strong> /{" "}
          <strong className="text-[#161514]">{totalPages === 0 ? 1 : totalPages}</strong>
        </div>

        <button
          type="button"
          onClick={() => setPage((old) => old + 1)}
          disabled={page >= totalPages - 1}
          className="cursor-pointer inline-flex items-center gap-1.5 px-3.5 py-2 font-semibold uppercase tracking-wider text-[#161514] bg-white border border-[#D8D2C5] hover:border-[#161514] disabled:opacity-40 disabled:cursor-not-allowed transition"
        >
          <span>Sau</span>
          <FiChevronRight className="size-3.5" />
        </button>
      </div>
    </div>
  );
};

const attributeLabels = {
  category: "loại trang phục",
  style: "phong cách",
  color: "màu",
  pattern: "họa tiết",
  material: "chất liệu",
  sleeve: "tay áo",
  neckline: "cổ áo",
  gender: "đối tượng",
};

export default function ComposedSearchSummary({ composition, onChangeMatchMode }) {
  const groups = [
    { label: "Giữ", entries: Object.entries(composition?.keep ?? {}) },
    { label: "Đổi", entries: Object.entries(composition?.change ?? {}) },
    { label: "Loại bỏ", entries: Object.entries(composition?.exclude ?? {}) },
  ].filter(({ entries }) => entries.length > 0);

  const unverified = composition?.unverifiedClauses ?? [];
  const alternatives = composition?.alternatives ?? [];
  if (groups.length === 0 && alternatives.length === 0 && unverified.length === 0) return null;

  const issues = composition?.closestMatchIssues ?? [];
  const deviations = issues.filter(({ reason }) => reason === "mismatch");
  const unknown = issues.filter(({ reason }) => reason === "unknown");
  const showClosest = composition?.matchMode === "closest";
  const showVerified = composition?.matchMode === "verified";
  const needsClarification = composition?.matchMode === "needsClarification";

  return (
    <div className="border border-[#E5E0D8] bg-[#FAF8F5] px-4 py-3 text-xs leading-relaxed text-[#6B655D]">
      <dl className="flex flex-wrap gap-x-6 gap-y-2">
        {groups.map(({ label, entries }) => (
          <div key={label} className="flex flex-wrap gap-x-2">
            <dt className="font-semibold text-[#161514]">{label}</dt>
            <dd>{entries.map(([key, values]) => `${attributeLabels[key]} ${values.join(" hoặc ")}`).join(" · ")}</dd>
          </div>
        ))}
      </dl>
      {alternatives.length > 0 && (
        <p className="mt-2">
          <span className="font-semibold text-[#161514]">Một trong các tổ hợp </span>
          {alternatives.map((option) => (
            Object.entries(option).map(([key, values]) => `${attributeLabels[key]} ${values.join(" hoặc ")}`).join(" + ")
          )).join(" / ")}
        </p>
      )}
      {unverified.length > 0 && (
        <p className="mt-2 text-[#A64B2E]">
          Cần mô tả rõ hơn để xác minh {unverified.map((clause) => `“${clause}”`).join(", ")}.
        </p>
      )}
      {(showVerified || showClosest || needsClarification) && (
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
          {!needsClarification && (
            <p className="font-medium text-[#161514]">
              {showClosest ? "Mẫu gần đúng hoặc chưa xác minh" : "Mẫu khớp theo thuộc tính đã lập chỉ mục"}
            </p>
          )}
          {(showClosest || composition.closestAvailable) && (
            <button
              type="button"
              onClick={onChangeMatchMode}
              className="border border-[#D8D2C5] px-3 py-1 font-medium text-[#161514] hover:border-[#161514]"
            >
              {showClosest ? "Quay lại mẫu khớp" : "Xem mẫu gần đúng"}
            </button>
          )}
        </div>
      )}
      {deviations.length > 0 && (
        <p className="mt-2 text-[#A64B2E]">
          Kết quả đầu tiên còn khác yêu cầu ở {deviations.map(({ attribute, actual }) => `${attributeLabels[attribute]} (${actual})`).join(", ")}.
        </p>
      )}
      {unknown.length > 0 && (
        <p className="mt-2">
          Kết quả đầu tiên chưa có thông tin về {unknown.map(({ attribute }) => attributeLabels[attribute]).join(", ")}.
        </p>
      )}
    </div>
  );
}

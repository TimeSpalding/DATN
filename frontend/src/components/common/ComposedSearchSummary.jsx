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

export default function ComposedSearchSummary({ composition }) {
  const groups = [
    { label: "Giữ", entries: Object.entries(composition?.keep ?? {}) },
    { label: "Đổi", entries: Object.entries(composition?.change ?? {}) },
    { label: "Loại bỏ", entries: Object.entries(composition?.exclude ?? {}) },
  ].filter(({ entries }) => entries.length > 0);

  if (groups.length === 0) return null;

  const issues = composition?.closestMatchIssues ?? [];
  const deviations = issues.filter(({ reason }) => reason === "mismatch");
  const unknown = issues.filter(({ reason }) => reason === "unknown");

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

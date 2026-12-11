import { ArrowRight, Loader2, X } from 'lucide-react';

export default function TryOnButton({ loading, disabled, elapsedTime, onCancel }) {
  return (
    <div className="flex flex-col items-center gap-3">
      <div className="flex flex-wrap items-center justify-center gap-3">
        <button
          type="submit"
          disabled={disabled}
          className={`
            group relative inline-flex items-center justify-center gap-3 px-10 py-4
            text-xs font-semibold tracking-[0.2em] uppercase
            transition-all duration-300 ease-out cursor-pointer
            ${disabled
              ? 'bg-[#E5E0D8] text-[#8C8476] cursor-not-allowed'
              : 'bg-[#C05A39] text-[#FAF8F5] hover:bg-[#A64B2E] shadow-sm hover:shadow-md hover:-translate-y-0.5 active:translate-y-0'
            }
          `}
        >
          {loading ? (
            <>
              <Loader2 className="w-4 h-4 text-[#FAF8F5] animate-spin" />
              <span>Đang Mô Phỏng Ướm Thử... ({elapsedTime}s)</span>
            </>
          ) : (
            <>
              <span>Ướm Thử Trang Phục Ngay</span>
              <ArrowRight className="w-4 h-4 text-[#FAF8F5] transition-transform group-hover:translate-x-1" />
            </>
          )}
        </button>

        {loading && onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="inline-flex items-center justify-center gap-2 px-6 py-4 border border-[#161514] bg-[#FAF8F5] text-[#161514] hover:bg-[#161514] hover:text-[#FAF8F5] text-xs font-semibold tracking-[0.18em] uppercase transition-colors cursor-pointer"
          >
            <X className="w-4 h-4" />
            <span>Hủy xử lý</span>
          </button>
        )}
      </div>

      {disabled && !loading && (
        <span className="text-[11px] text-[#8C8476] font-normal tracking-wide">
          Vui lòng chọn hoặc tải đủ ảnh Người Mặc &amp; Trang Phục để bắt đầu ướm thử
        </span>
      )}
    </div>
  );
}

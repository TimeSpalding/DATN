import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { Clock, Trash2, AlertCircle, Loader2, RefreshCw, ImageOff, Maximize2 } from 'lucide-react';
import FittingStudio from '../components/common/FittingStudio';
import GarmentCatalog from '../components/common/GarmentCatalog';
import StudioBenefits from '../components/common/StudioBenefits';
import BlurredPageBackdrop from '../components/ui/BlurredPageBackdrop';
import { ImagePreviewModal } from '../components/common/ImagePreviewModal';
import {
  getTryOnHistory,
  deleteTryOnHistory,
  fetchPrivateTryOnImageBlob,
} from '../services/tryonService';
import { useCart } from '../contexts/CartContext';

const isNumericHistoryId = (id) => /^\d+$/.test(String(id ?? ''));

function PrivateTryOnHistoryImage({ item, onPreview }) {
  const [blobUrl, setBlobUrl] = useState(null);
  const [failed, setFailed] = useState(false);
  const usePrivateApi = isNumericHistoryId(item?.id);

  useEffect(() => {
    if (!usePrivateApi || !item?.id) return undefined;
    let active = true;
    let createdUrl = null;
    const controller = new AbortController();

    fetchPrivateTryOnImageBlob(item.id, 'result', controller.signal)
      .then((blob) => {
        if (!active) return;
        createdUrl = URL.createObjectURL(blob);
        setBlobUrl(createdUrl);
        setFailed(false);
      })
      .catch(() => {
        if (active && !controller.signal.aborted) {
          setFailed(true);
        }
      });

    return () => {
      active = false;
      controller.abort();
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [item?.id, usePrivateApi]);

  const resolvedSrc = usePrivateApi ? blobUrl : item?.resultImageUrl;

  if (failed) {
    return (
      <div className="flex flex-col items-center justify-center text-center p-4 gap-2 text-[#8C8476]">
        <ImageOff className="w-6 h-6" />
        <span className="text-[10.5px] font-medium uppercase tracking-wider">
          Ảnh kết quả không khả dụng
        </span>
      </div>
    );
  }

  if (!resolvedSrc) {
    return (
      <div className="flex flex-col items-center justify-center text-center p-4 gap-2 text-[#8C8476]">
        <Loader2 className="w-5 h-5 animate-spin" />
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={() => onPreview({ ...item, resolvedPreviewUrl: resolvedSrc })}
      className="relative w-full h-full block cursor-zoom-in group/img"
      title="Nhấn để phóng to kết quả thử đồ"
    >
      <img
        src={resolvedSrc}
        alt="Phiên thử đồ"
        className="w-full h-full object-cover transition-transform duration-500 group-hover/img:scale-105"
      />
      <span className="absolute top-2.5 right-2.5 w-7 h-7 bg-[#FAF8F5]/90 border border-[#E5E0D8] text-[#161514] flex items-center justify-center opacity-0 group-hover/img:opacity-100 transition-opacity">
        <Maximize2 className="w-3.5 h-3.5" />
      </span>
    </button>
  );
}

const HISTORY_STATUS_CONFIG = {
  QUEUED: { label: 'Đang chờ', className: 'bg-[#F3EFE6] text-[#8C8476] border-[#D8D2C5]' },
  PROCESSING: { label: 'Đang xử lý', className: 'bg-[#FAF8F5] text-[#C05A39] border-[#C05A39]/40' },
  FAILED: { label: 'Thất bại', className: 'bg-[#FAF8F5] text-[#C05A39] border-[#C05A39]' },
  CANCELLED: { label: 'Đã hủy', className: 'bg-[#F3EFE6] text-[#6B655D] border-[#D8D2C5]' },
  COMPLETED: { label: 'Hoàn tất', className: 'bg-[#F7F5F0] text-[#161514] border-[#E5E0D8]' },
};

export default function TryOn() {
  const location = useLocation();
  const { showToast } = useCart();
  const initialGarment = location.state?.selectedGarment || null;

  const [activeGarment, setActiveGarment] = useState(initialGarment);
  const [historyItems, setHistoryItems] = useState([]);
  const [showHistory, setShowHistory] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [previewHistoryItem, setPreviewHistoryItem] = useState(null);

  const fetchHistory = async () => {
    setLoadingHistory(true);
    try {
      const res = await getTryOnHistory({ page: 0, size: 10 });
      setHistoryItems(res?.data?.results || []);
    } catch (e) {
      console.error('Failed to load history', e);
    } finally {
      setLoadingHistory(false);
    }
  };

  const handleToggleHistory = () => {
    const nextOpen = !showHistory;
    setShowHistory(nextOpen);
    if (nextOpen) {
      fetchHistory();
    }
  };

  const handleDeleteRecord = async (id) => {
    try {
      await deleteTryOnHistory(id);
      setHistoryItems((prev) => prev.filter((item) => item.id !== id));
      showToast('Đã xóa phiên thử đồ khỏi nhật ký', 'info');
    } catch {
      showToast('Không thể xóa phiên thử đồ', 'error');
    }
  };

  return (
    <div className="w-full flex flex-col items-center pb-20 bg-[#FAF8F5]">
      {/* 1. Fitting Studio Master Stage over Soft Editorial Backdrop */}
      <BlurredPageBackdrop variant="studio" className="w-full pt-6">
        <FittingStudio initialGarment={activeGarment} />
      </BlurredPageBackdrop>

      {/* 2. History Drawer Trigger */}
      <div className="w-full max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 mt-4">
        <div className="flex items-center justify-between border-t border-[#E5E0D8] pt-8">
          <div className="flex items-center gap-2">
            <Clock className="w-4 h-4 text-[#8C8476]" />
            <span className="text-[11px] font-semibold uppercase tracking-[0.2em] text-[#161514]">
              NHẬT KÝ CÁC PHIÊN ƯỚM THỬ TRANG PHỤC
            </span>
          </div>

          <div className="flex items-center gap-2">
            {showHistory && (
              <button
                type="button"
                onClick={fetchHistory}
                disabled={loadingHistory}
                className="px-3 py-2 text-[10.5px] font-medium tracking-wider uppercase border border-[#E5E0D8] text-[#6B655D] hover:border-[#161514] hover:text-[#161514] transition-all cursor-pointer inline-flex items-center gap-1.5 disabled:opacity-50"
                title="Làm mới nhật ký thử đồ"
              >
                <RefreshCw className={`w-3 h-3 ${loadingHistory ? 'animate-spin' : ''}`} />
                <span>Làm mới</span>
              </button>
            )}
            <button
              type="button"
              onClick={handleToggleHistory}
              className="px-4 py-2 text-[10.5px] font-medium tracking-wider uppercase border border-[#161514] text-[#161514] hover:bg-[#161514] hover:text-[#FAF8F5] transition-all cursor-pointer"
            >
              {showHistory ? 'Thu gọn nhật ký' : 'Mở nhật ký thử đồ'}
            </button>
          </div>
        </div>

        {/* History Accordion Body */}
        {showHistory && (
          <div className="mt-6 p-6 bg-[#F7F5F0] border border-[#E5E0D8]">
            {loadingHistory ? (
              <p className="text-xs text-[#8C8476] text-center py-6">Đang tải nhật ký...</p>
            ) : historyItems.length === 0 ? (
              <p className="text-xs text-[#8C8476] text-center py-6">Chưa có phiên ướm thử nào được lưu trong kho dữ liệu.</p>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-6">
                {historyItems.map((item) => {
                  const status = item.status || (item.resultImageUrl ? 'COMPLETED' : 'QUEUED');
                  const statusMeta = HISTORY_STATUS_CONFIG[status] || HISTORY_STATUS_CONFIG.COMPLETED;

                  return (
                    <div
                      key={item.id}
                      className="relative group bg-[#FAF8F5] border border-[#E5E0D8]"
                    >
                      <div className="relative aspect-[3/4] bg-[#F3EFE6] overflow-hidden flex items-center justify-center">
                        {item.resultImageUrl ? (
                          <PrivateTryOnHistoryImage
                            item={item}
                            onPreview={setPreviewHistoryItem}
                          />
                        ) : status === 'FAILED' ? (
                          <div className="flex flex-col items-center justify-center text-center p-4 gap-2 text-[#C05A39]">
                            <AlertCircle className="w-6 h-6" />
                            <span className="text-[10.5px] font-semibold uppercase tracking-wider">
                              Thử đồ thất bại
                            </span>
                            {item.errorMessage && (
                              <span className="text-[10px] text-[#8C8476] line-clamp-3">
                                {item.errorMessage}
                              </span>
                            )}
                          </div>
                        ) : status === 'PROCESSING' ? (
                          <div className="flex flex-col items-center justify-center text-center p-4 gap-2 text-[#C05A39]">
                            <Loader2 className="w-6 h-6 animate-spin" />
                            <span className="text-[10.5px] font-medium uppercase tracking-wider">
                              Đang xử lý...
                            </span>
                          </div>
                        ) : status === 'CANCELLED' ? (
                          <div className="flex flex-col items-center justify-center text-center p-4 gap-2 text-[#8C8476]">
                            <ImageOff className="w-6 h-6" />
                            <span className="text-[10.5px] font-medium uppercase tracking-wider">
                              Phiên thử đồ đã hủy
                            </span>
                          </div>
                        ) : status === 'COMPLETED' ? (
                          <div className="flex flex-col items-center justify-center text-center p-4 gap-2 text-[#8C8476]">
                            <ImageOff className="w-6 h-6" />
                            <span className="text-[10.5px] font-medium uppercase tracking-wider">
                              Ảnh kết quả không khả dụng
                            </span>
                          </div>
                        ) : (
                          <div className="flex flex-col items-center justify-center text-center p-4 gap-2 text-[#8C8476]">
                            <Clock className="w-6 h-6" />
                            <span className="text-[10.5px] font-medium uppercase tracking-wider">
                              Đang chờ xử lý...
                            </span>
                          </div>
                        )}
                      </div>

                      <div className="p-3 flex items-center justify-between gap-2 text-[10px] tracking-wider text-[#8C8476] uppercase">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="truncate">{new Date(item.createdAt).toLocaleDateString('vi-VN')}</span>
                          <span className={`px-1.5 py-0.5 text-[9px] border ${statusMeta.className}`}>
                            {statusMeta.label}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleDeleteRecord(item.id);
                          }}
                          className="p-1 text-[#8C8476] hover:text-[#C05A39] transition-colors shrink-0 cursor-pointer"
                          title="Xóa phiên thử đồ"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {/* 3. Quick Curated Garment Tray to Pick More Outfits */}
      <GarmentCatalog
        selectedGarmentId={activeGarment?.id}
        onSelectGarment={(garment) => {
          setActiveGarment(garment);
          const studioEl = document.getElementById('studio');
          if (studioEl) studioEl.scrollIntoView({ behavior: 'smooth' });
        }}
      />

      {/* 4. Atelier Pillars */}
      <StudioBenefits />

      {previewHistoryItem && (
        <ImagePreviewModal
          imageUrl={previewHistoryItem.resolvedPreviewUrl || previewHistoryItem.resultImageUrl}
          alt="Kết quả phiên thử đồ"
          title={`Phiên thử đồ (${new Date(previewHistoryItem.createdAt).toLocaleDateString('vi-VN')})`}
          onClose={() => setPreviewHistoryItem(null)}
        />
      )}
    </div>
  );
}

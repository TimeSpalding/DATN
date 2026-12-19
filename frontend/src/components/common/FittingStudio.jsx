import { useState, useEffect, useRef, useCallback } from 'react';
import { Plus, Equal, AlertCircle, Camera } from 'lucide-react';
import ImageUploader from './ImageUploader';
import ResultViewer from './ResultViewer';
import TryOnButton from './TryOnButton';
import { PRESET_MODELS, CATALOG_PRODUCTS } from '../../mocks/catalogData';
import {
  requestTryOn,
  cancelTryOnJob,
  validateTryOnUploadFile,
  fetchPrivateTryOnImageBlob,
} from '../../services/tryonService';
import { useCart } from '../../contexts/CartContext';
import { resolveImageUrl } from '../../utils/imageUrl';

const normalizeTryOnCategory = (rawCategory) => {
  const value = String(rawCategory || '').trim().toLowerCase();
  if (value === 'lower' || value.includes('quần') || value.includes('skirt') || value.includes('chân váy')) {
    return 'lower';
  }
  if (value === 'overall' || value === 'dress' || value.includes('đầm') || value.includes('váy') || value.includes('áo dài')) {
    return 'overall';
  }
  return 'upper';
};

const STATUS_BADGE_MAP = {
  QUEUED: {
    label: 'Đang chờ hàng đợi',
    className: 'text-[#8C8476] border-[#D8D2C5] bg-[#F7F5F0]',
  },
  PROCESSING: {
    label: 'Đang xử lý AI',
    className: 'text-[#C05A39] border-[#C05A39]/40 bg-[#FAF8F5]',
  },
  FAILED: {
    label: 'Thất bại',
    className: 'text-[#C05A39] border-[#C05A39] bg-[#FAF8F5]',
  },
  COMPLETED: {
    label: 'Hoàn tất',
    className: 'text-[#C05A39] border-[#C05A39]/30',
  },
};

export default function FittingStudio({ initialGarment = null }) {
  const { addToCart, showToast } = useCart();

  const defaultGarment = initialGarment || CATALOG_PRODUCTS[0];
  const initialClothUrl = resolveImageUrl(defaultGarment?.image);
  const [personImg, setPersonImg] = useState(PRESET_MODELS[0].image);
  const [clothImg, setClothImg] = useState(initialClothUrl);
  const [personPreview, setPersonPreview] = useState(PRESET_MODELS[0].image);
  const [clothPreview, setClothPreview] = useState(initialClothUrl);
  const [selectedModelId, setSelectedModelId] = useState('studio-female');
  const [isCustomModel, setIsCustomModel] = useState(false);
  const [selectedGarment, setSelectedGarment] = useState(defaultGarment);
  const [category, setCategory] = useState(normalizeTryOnCategory(defaultGarment?.category));
  const [loading, setLoading] = useState(false);
  const [jobStatus, setJobStatus] = useState(null);
  const [resultImgUrl, setResultImgUrl] = useState(null);
  const [errorMsg, setErrorMsg] = useState('');
  const [elapsedTime, setElapsedTime] = useState(0);

  const personObjectUrlRef = useRef(null);
  const clothObjectUrlRef = useRef(null);
  const resultObjectUrlRef = useRef(null);
  const pollAbortControllerRef = useRef(null);
  const activeJobIdRef = useRef(null);
  const cancelledByUserRef = useRef(false);

  const revokeObjectUrl = useCallback((urlRef) => {
    if (urlRef.current) {
      URL.revokeObjectURL(urlRef.current);
      urlRef.current = null;
    }
  }, []);

  const setObjectPreview = useCallback((urlRef, file) => {
    revokeObjectUrl(urlRef);
    const url = URL.createObjectURL(file);
    urlRef.current = url;
    return url;
  }, [revokeObjectUrl]);

  const loadModelPreset = useCallback((model) => {
    setSelectedModelId(model.id);
    setIsCustomModel(false);
    revokeObjectUrl(personObjectUrlRef);
    setPersonPreview(model.image);
    setPersonImg(model.image);
  }, [revokeObjectUrl]);

  const loadGarmentPreset = useCallback((garment) => {
    const resolvedUrl = resolveImageUrl(garment?.image);
    setSelectedGarment(garment);
    setCategory(normalizeTryOnCategory(garment?.category));
    revokeObjectUrl(clothObjectUrlRef);
    setClothPreview(resolvedUrl);
    setClothImg(resolvedUrl);
  }, [revokeObjectUrl]);

  useEffect(() => () => {
    pollAbortControllerRef.current?.abort();
    revokeObjectUrl(personObjectUrlRef);
    revokeObjectUrl(clothObjectUrlRef);
    revokeObjectUrl(resultObjectUrlRef);
  }, [revokeObjectUrl]);

  // Loading timer
  useEffect(() => {
    let timer;
    if (loading) {
      timer = setInterval(() => setElapsedTime((p) => p + 1), 1000);
    }
    return () => {
      if (timer) clearInterval(timer);
    };
  }, [loading]);

  // If initialGarment changes from outside (e.g., user selects from GarmentCatalog)
  useEffect(() => {
    if (!initialGarment) return undefined;
    let cancelled = false;
    queueMicrotask(() => {
      if (!cancelled) {
        loadGarmentPreset(initialGarment);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [initialGarment, loadGarmentPreset]);

  const handleCustomModelUpload = (file) => {
    if (!file) return;
    try {
      validateTryOnUploadFile(file);
    } catch (err) {
      setErrorMsg(err.message);
      return;
    }
    setErrorMsg('');
    setPersonImg(file);
    setPersonPreview(setObjectPreview(personObjectUrlRef, file));
    setIsCustomModel(true);
    setSelectedModelId('custom');
    showToast('Đã tải lên ảnh chân dung của quý khách');
  };

  const handleCustomClothUpload = (file) => {
    if (!file) return;
    try {
      validateTryOnUploadFile(file);
    } catch (err) {
      setErrorMsg(err.message);
      return;
    }
    setErrorMsg('');
    const previewUrl = setObjectPreview(clothObjectUrlRef, file);
    setClothImg(file);
    setClothPreview(previewUrl);
    setSelectedGarment({
      id: `custom-${Date.now()}`,
      name: file.name.replace(/\.[^/.]+$/, ''),
      price: 'Thiết Kế Tùy Chọn',
      category: category,
      rawPrice: 450000,
      image: previewUrl
    });
    showToast('Đã tải lên ảnh trang phục tùy chọn');
  };

  const handleCancelTryOn = useCallback(() => {
    cancelledByUserRef.current = true;
    const jobIdToCancel = activeJobIdRef.current;
    activeJobIdRef.current = null;
    pollAbortControllerRef.current?.abort();
    pollAbortControllerRef.current = null;
    setLoading(false);
    setJobStatus(null);
    setElapsedTime(0);
    setErrorMsg('');
    if (jobIdToCancel) {
      cancelTryOnJob(jobIdToCancel).catch(() => {});
    }
    showToast('Đã hủy phiên thử đồ', 'info');
  }, [showToast]);

  const handleSubmitTryOn = async (e) => {
    e.preventDefault();
    if (!personImg || !clothImg) {
      setErrorMsg('Vui lòng chọn hoặc tải đủ ảnh Người Mặc & Trang Phục');
      return;
    }

    pollAbortControllerRef.current?.abort();
    const controller = new AbortController();
    pollAbortControllerRef.current = controller;
    activeJobIdRef.current = null;
    cancelledByUserRef.current = false;

    setLoading(true);
    setJobStatus('QUEUED');
    setErrorMsg('');
    setResultImgUrl(null);
    setElapsedTime(0);

    try {
      const response = await requestTryOn({
        personImage: personImg,
        clothImage: clothImg,
        category,
        signal: controller.signal,
        onJobCreated: (jobId) => {
          activeJobIdRef.current = jobId;
        },
        onStatusChange: (nextStatus) => {
          if (!controller.signal.aborted && nextStatus) {
            setJobStatus(nextStatus);
          }
        },
      });

      if (response?.data?.resultImageUrl || response?.data?.historyId) {
        let displayUrl = response.data.resultImageUrl;
        if (response.data.historyId) {
          try {
            const blob = await fetchPrivateTryOnImageBlob(
              response.data.historyId,
              'result',
              controller.signal
            );
            revokeObjectUrl(resultObjectUrlRef);
            displayUrl = URL.createObjectURL(blob);
            resultObjectUrlRef.current = displayUrl;
          } catch (blobErr) {
            if (controller.signal.aborted || blobErr?.name === 'AbortError' || blobErr?.code === 'ERR_CANCELED') {
              return;
            }
            console.warn('Fallback to direct resultImageUrl after private fetch error:', blobErr?.message);
          }
        }
        setJobStatus('COMPLETED');
        setResultImgUrl(displayUrl);
        showToast('Ướm thử hoàn tất. Kết quả hiển thị trên gương soi.');
      } else {
        throw new Error('Không nhận được dữ liệu kết quả từ phòng đo.');
      }
    } catch (err) {
      if (
        cancelledByUserRef.current ||
        controller.signal.aborted ||
        err?.name === 'AbortError' ||
        err?.code === 'ERR_CANCELED' ||
        err?.isCancelled
      ) {
        return;
      }
      console.error('TryOn execution error:', err);
      setJobStatus('FAILED');
      setErrorMsg(err.message || 'Đã có sự cố khi kết nối phòng đo.');
    } finally {
      if (pollAbortControllerRef.current === controller) {
        activeJobIdRef.current = null;
        setLoading(false);
      }
    }
  };

  const handleAddToCartResult = () => {
    if (!selectedGarment) return;
    const hasVariants =
      (Array.isArray(selectedGarment.variants) && selectedGarment.variants.some((v) => v?.id || v?.variantId)) ||
      (Array.isArray(selectedGarment.sizes) && selectedGarment.sizes.some((s) => s?.variantId || s?.id));
    if (!hasVariants || String(selectedGarment.id || '').startsWith('custom-')) {
      showToast(
        'Đây là ảnh mẫu thử minh họa. Vui lòng chọn một sản phẩm trong bộ sưu tập bên dưới để thêm vào túi đồ.',
        'info'
      );
      return;
    }
    addToCart(selectedGarment, null, null, 1, true);
  };

  const activeBadge = jobStatus ? STATUS_BADGE_MAP[jobStatus] : null;
  const resultHeaderRight = activeBadge ? (
    <span className={`text-[9.5px] font-semibold tracking-wider border px-2.5 py-0.5 uppercase ${activeBadge.className}`}>
      {activeBadge.label}
    </span>
  ) : null;

  return (
    <section id="studio" className="w-full max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-16">
      {/* Studio Editorial Header */}
      <div className="text-center max-w-2xl mx-auto mb-12">
        <p className="text-[10px] font-semibold tracking-[0.25em] text-[#C05A39] uppercase mb-2">
          SUITE D'ESSAYAGE &bull; PHÒNG THỬ ĐỒ TRỰC TUYẾN
        </p>

        <h2 className="font-serif-luxury text-3xl sm:text-4xl font-normal text-[#161514] tracking-wide text-balance">
          Gương Soi Thời Trang Kỹ Thuật Số
        </h2>

        <div className="w-12 h-[1px] bg-[#C05A39] mx-auto my-4" />

        <p className="text-xs sm:text-sm text-[#6B655D] leading-relaxed max-w-xl mx-auto">
          Mô phỏng chân thực độ rủ sợi dệt, nếp gấp vải và phom dáng trang phục trên người mặc theo tiêu chuẩn thời trang tinh tế của Maison.
        </p>

        {/* Tailoring Sub-notes */}
        <div className="flex flex-wrap items-center justify-center gap-x-6 gap-y-2 mt-4 text-[10.5px] font-medium tracking-wider uppercase text-[#8C8476]">
          <span>Mô Phỏng Cấu Trúc Sợi Dệt</span>
          <span>&bull;</span>
          <span>Kết Xuất Bất Đồng Bộ</span>
          <span>&bull;</span>
          <span>Bảo Mật Hình Ảnh</span>
        </div>
      </div>

      {/* Main Studio Stage Box */}
      <div className="bg-[#FAF8F5]/95 border border-[#E5E0D8] p-6 sm:p-8 lg:p-10 shadow-xs">
        <form onSubmit={handleSubmitTryOn}>
          {/* 3-Column Fitting Stage */}
          <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_2.5rem_minmax(0,1fr)_2.5rem_minmax(0,1fr)] lg:items-center lg:gap-4 xl:gap-6">
            
            {/* 1. Model Column */}
            <ImageUploader
              label="01. Người Mặc"
              icon="person"
              file={personImg}
              preview={personPreview}
              onFileChange={handleCustomModelUpload}
              onClear={() => {
                revokeObjectUrl(personObjectUrlRef);
                setPersonImg(null);
                setPersonPreview(null);
                setIsCustomModel(false);
              }}
              headerRight={
                <div className="inline-flex items-center border border-[#E5E0D8] bg-[#F7F5F0] text-[9.5px] font-medium uppercase">
                  <button
                    type="button"
                    onClick={() => loadModelPreset(PRESET_MODELS[0])}
                    className={`px-2.5 py-1 transition-all cursor-pointer ${selectedModelId === 'studio-female' && !isCustomModel ? 'bg-[#161514] text-[#FAF8F5]' : 'text-[#6B655D] hover:text-[#161514]'}`}
                  >
                    Nữ
                  </button>
                  <button
                    type="button"
                    onClick={() => loadModelPreset(PRESET_MODELS[1])}
                    className={`px-2.5 py-1 transition-all cursor-pointer ${selectedModelId === 'studio-male' && !isCustomModel ? 'bg-[#161514] text-[#FAF8F5]' : 'text-[#6B655D] hover:text-[#161514]'}`}
                  >
                    Nam
                  </button>
                  <label className={`px-2 py-1 transition-all cursor-pointer flex items-center gap-1 ${isCustomModel ? 'bg-[#161514] text-[#FAF8F5]' : 'text-[#6B655D] hover:text-[#161514]'}`}>
                    <Camera className="w-2.5 h-2.5" />
                    <span>Tải ảnh</span>
                    <input
                      type="file"
                      accept="image/jpeg,image/png,image/webp"
                      className="hidden"
                      onChange={(e) => {
                        const selected = e.target.files?.[0];
                        e.target.value = '';
                        if (selected) handleCustomModelUpload(selected);
                      }}
                    />
                  </label>
                </div>
              }
              helperText="Tải ảnh chính diện hoặc chọn mẫu Nữ / Nam"
            />

            {/* Plus Operator */}
            <div className="flex w-8 h-8 bg-[#F3EFE6] border border-[#E5E0D8] items-center justify-center justify-self-center text-[#8C8476] lg:mt-6">
              <Plus className="w-3.5 h-3.5" />
            </div>

            {/* 2. Garment Column */}
            <ImageUploader
              label="02. Trang Phục"
              icon="cloth"
              file={clothImg}
              preview={clothPreview}
              onFileChange={handleCustomClothUpload}
              onClear={() => {
                revokeObjectUrl(clothObjectUrlRef);
                setClothImg(null);
                setClothPreview(null);
                setSelectedGarment(null);
              }}
              headerRight={
                <div className="inline-flex items-center border border-[#E5E0D8] bg-[#F7F5F0] text-[9.5px] font-medium uppercase">
                  <button
                    type="button"
                    onClick={() => setCategory('upper')}
                    className={`px-2.5 py-1 transition-all cursor-pointer ${category === 'upper' ? 'bg-[#161514] text-[#FAF8F5]' : 'text-[#6B655D] hover:text-[#161514]'}`}
                  >
                    Áo
                  </button>
                  <button
                    type="button"
                    onClick={() => setCategory('lower')}
                    className={`px-2.5 py-1 transition-all cursor-pointer ${category === 'lower' ? 'bg-[#161514] text-[#FAF8F5]' : 'text-[#6B655D] hover:text-[#161514]'}`}
                  >
                    Quần
                  </button>
                  <button
                    type="button"
                    onClick={() => setCategory('overall')}
                    className={`px-2.5 py-1 transition-all cursor-pointer ${category === 'overall' ? 'bg-[#161514] text-[#FAF8F5]' : 'text-[#6B655D] hover:text-[#161514]'}`}
                  >
                    Đầm
                  </button>
                </div>
              }
              helperText="Chọn từ tủ đồ hoặc tải ảnh của quý khách"
            />

            {/* Equal Operator */}
            <div className="flex w-8 h-8 bg-[#161514] text-[#FAF8F5] items-center justify-center justify-self-center lg:mt-6">
              <Equal className="w-3.5 h-3.5" />
            </div>

            {/* 3. Fitting Result Column */}
            <ResultViewer
              loading={loading}
              jobStatus={jobStatus}
              resultImgUrl={resultImgUrl}
              originalModelUrl={personPreview}
              elapsedTime={elapsedTime}
              onAddToCart={handleAddToCartResult}
              onCancel={handleCancelTryOn}
              headerRight={resultHeaderRight}
            />
          </div>

          {/* Queue / Processing Progress Notice */}
          {loading && (jobStatus === 'QUEUED' || jobStatus === 'PROCESSING') && (
            <div className="mt-5 max-w-md mx-auto text-center">
              <p className="text-[11px] uppercase tracking-wider text-[#8C8476]">
                {jobStatus === 'QUEUED'
                  ? `Phiên thử đồ đang ở trạng thái chờ xử lý (${elapsedTime}s)...`
                  : `Đang thực hiện mô phỏng trang phục trên mô hình AI (${elapsedTime}s)...`}
              </p>
            </div>
          )}

          {/* Error Notice */}
          {errorMsg && (
            <div className="mt-6 max-w-md mx-auto">
              <div className="flex items-center gap-2.5 px-4 py-2.5 bg-[#FAF8F5] border border-[#C05A39] text-[#C05A39] text-xs">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{errorMsg}</span>
              </div>
            </div>
          )}

          {/* Action Area */}
          <div className="mt-10 mb-2 flex flex-col items-center">
            <TryOnButton
              loading={loading}
              disabled={loading || !personImg || !clothImg}
              elapsedTime={elapsedTime}
              onCancel={handleCancelTryOn}
            />

            <p className="text-[11px] text-[#8C8476] text-center mt-4 max-w-md leading-relaxed">
              Lời khuyên ướm thử: Hãy chọn ảnh chụp toàn thân hoặc bán thân đứng thẳng với ánh sáng tự nhiên để đạt độ sắc nét và rủ vải tinh tế nhất.
            </p>
          </div>
        </form>
      </div>
    </section>
  );
}

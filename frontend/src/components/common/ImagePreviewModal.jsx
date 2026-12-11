import { useState, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { FiX, FiZoomIn, FiZoomOut, FiMaximize } from 'react-icons/fi';
import { resolveImageUrl } from '../../utils/imageUrl';
import { getImageBlob } from '../../services/imageService';

const FALLBACK_IMAGE_URL = '/samples/cloth-1.jpg';

export const ImagePreviewModal = ({
  imageId,
  imageUrl,
  alt,
  title,
  onClose,
}) => {
  const [scale, setScale] = useState(1);
  const [origin, setOrigin] = useState({ x: 50, y: 50 });
  const [overrideSrc, setOverrideSrc] = useState('');
  const dialogRef = useRef(null);
  const cardRef = useRef(null);
  const stageRef = useRef(null);
  const blobUrlRef = useRef('');
  const triedBlobRef = useRef(false);
  const pressedOutsideRef = useRef(false);

  const baseUrl = imageUrl || resolveImageUrl(undefined, imageId) || FALLBACK_IMAGE_URL;
  const activeImageUrl = overrideSrc || baseUrl;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) {
      dialog.showModal();
    }

    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
      }
    };

    const handleKeyUp = (event) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        requestAnimationFrame(() => {
          if (dialogRef.current?.open) {
            dialogRef.current.close();
          }
        });
      }
    };

    window.addEventListener('keydown', handleKeyDown, true);
    window.addEventListener('keyup', handleKeyUp, true);
    return () => {
      window.removeEventListener('keydown', handleKeyDown, true);
      window.removeEventListener('keyup', handleKeyUp, true);
      if (blobUrlRef.current) {
        URL.revokeObjectURL(blobUrlRef.current);
        blobUrlRef.current = '';
      }
    };
  }, []);

  const requestClose = () => {
    if (dialogRef.current?.open) {
      dialogRef.current.close();
    } else {
      onClose?.();
    }
  };

  const isPointInsideCard = (clientX, clientY) => {
    const card = cardRef.current;
    if (!card) return false;
    const rect = card.getBoundingClientRect();
    return (
      clientX >= rect.left &&
      clientX <= rect.right &&
      clientY >= rect.top &&
      clientY <= rect.bottom
    );
  };

  const handleDialogPointerDown = (event) => {
    pressedOutsideRef.current = !isPointInsideCard(event.clientX, event.clientY);
  };

  const handleDialogPointerUp = (event) => {
    if (pressedOutsideRef.current && !isPointInsideCard(event.clientX, event.clientY)) {
      requestClose();
    }
    pressedOutsideRef.current = false;
  };

  const handleImageError = () => {
    if (imageId && !triedBlobRef.current) {
      triedBlobRef.current = true;
      getImageBlob(imageId)
        .then((blob) => {
          const objectUrl = URL.createObjectURL(blob);
          if (blobUrlRef.current) {
            URL.revokeObjectURL(blobUrlRef.current);
          }
          blobUrlRef.current = objectUrl;
          setOverrideSrc(objectUrl);
        })
        .catch(() => {
          setOverrideSrc(FALLBACK_IMAGE_URL);
        });
      return;
    }

    if (activeImageUrl !== FALLBACK_IMAGE_URL) {
      setOverrideSrc(FALLBACK_IMAGE_URL);
    }
  };

  const handleZoomIn = () => setScale((s) => Math.min(s + 0.5, 4));

  const handleZoomOut = () => {
    setScale((s) => {
      const newScale = Math.max(s - 0.5, 1);
      if (newScale === 1) {
        setOrigin({ x: 50, y: 50 });
      }
      return newScale;
    });
  };

  const handleReset = () => {
    setScale(1);
    setOrigin({ x: 50, y: 50 });
  };

  const handleWheel = (e) => {
    if (e.deltaY < 0) {
      handleZoomIn();
    } else {
      handleZoomOut();
    }
  };

  const handlePointerMove = (e) => {
    if (scale <= 1 || !stageRef.current) return;
    const rect = stageRef.current.getBoundingClientRect();
    let clientX = e.clientX;
    let clientY = e.clientY;

    if (e.touches && e.touches.length > 0) {
      clientX = e.touches[0].clientX;
      clientY = e.touches[0].clientY;
    }

    const x = ((clientX - rect.left) / rect.width) * 100;
    const y = ((clientY - rect.top) / rect.height) * 100;
    setOrigin({ x, y });
  };

  const handleStageClick = (e) => {
    e.stopPropagation();

    if (scale > 1) {
      handleReset();
      return;
    }

    if (stageRef.current) {
      const rect = stageRef.current.getBoundingClientRect();
      const x = ((e.clientX - rect.left) / rect.width) * 100;
      const y = ((e.clientY - rect.top) / rect.height) * 100;
      setOrigin({ x, y });
    }
    setScale(2.5);
  };

  const headingText = title || alt || 'Xem Chi Tiết Hình Ảnh';

  return createPortal(
    <dialog
      ref={dialogRef}
      data-image-lightbox-open="true"
      {...{ closedby: 'any' }}
      aria-label={headingText}
      onClose={(e) => {
        e.stopPropagation();
        onClose?.();
      }}
      onCancel={(e) => {
        e.preventDefault();
        e.stopPropagation();
        requestClose();
      }}
      onPointerDown={handleDialogPointerDown}
      onPointerUp={handleDialogPointerUp}
      className="m-auto w-fit max-w-[92vw] max-h-[92vh] bg-transparent p-0 border-0 overflow-visible text-[#FAF8F5] backdrop:bg-[#161514]/65 backdrop:backdrop-blur-[2px]"
    >
      <div
        ref={cardRef}
        onClick={(e) => e.stopPropagation()}
        className="relative flex flex-col bg-[#161514] border border-[#2E2B27] shadow-2xl max-w-[90vw] max-h-[90vh]"
      >
        {/* Top Lightbox Toolbar */}
        <div className="flex items-center justify-between gap-4 px-4 py-2.5 border-b border-[#2E2B27] bg-[#161514]">
          <span className="text-[10.5px] font-semibold uppercase tracking-[0.18em] text-[#D8D2C5] truncate max-w-[45vw]">
            {headingText}
          </span>
          <div className="flex items-center gap-2.5 shrink-0">
            <div className="flex items-center gap-1.5 border border-[#2E2B27] px-2 py-1">
              <button
                type="button"
                onClick={handleZoomOut}
                className="text-[#D8D2C5] hover:text-[#C05A39] transition cursor-pointer p-0.5"
                title="Thu nhỏ"
                aria-label="Thu nhỏ"
              >
                <FiZoomOut className="size-3.5" />
              </button>
              <button
                type="button"
                onClick={handleReset}
                className="text-[#D8D2C5] hover:text-[#C05A39] transition cursor-pointer px-1 text-[10px] font-semibold min-w-[38px] text-center"
                title="Kích thước gốc"
              >
                {Math.round(scale * 100)}%
              </button>
              <button
                type="button"
                onClick={handleZoomIn}
                className="text-[#D8D2C5] hover:text-[#C05A39] transition cursor-pointer p-0.5"
                title="Phóng to"
                aria-label="Phóng to"
              >
                <FiZoomIn className="size-3.5" />
              </button>
              <button
                type="button"
                onClick={handleReset}
                className="text-[#D8D2C5] hover:text-[#C05A39] transition cursor-pointer p-0.5"
                title="Đặt lại khung nhìn"
                aria-label="Đặt lại khung nhìn"
              >
                <FiMaximize className="size-3.5" />
              </button>
            </div>

            <button
              type="button"
              onClick={requestClose}
              aria-label="Đóng cửa sổ xem ảnh"
              className="p-1.5 text-[#D8D2C5] hover:text-[#FAF8F5] hover:bg-[#2E2B27] transition cursor-pointer"
            >
              <FiX className="size-4.5" />
            </button>
          </div>
        </div>

        {/* Centered Image Frame */}
        <div
          ref={stageRef}
          className={`relative bg-[#1E1C1A] overflow-hidden flex items-center justify-center ${
            scale > 1 ? 'cursor-zoom-out' : 'cursor-zoom-in'
          }`}
          onClick={handleStageClick}
          onWheel={handleWheel}
          onMouseMove={handlePointerMove}
          onTouchMove={handlePointerMove}
        >
          <img
            src={activeImageUrl}
            alt={alt || title || `Xem ảnh ${imageId || ''}`}
            draggable={false}
            onError={handleImageError}
            className="block max-h-[82vh] max-w-[88vw] w-auto h-auto object-contain select-none"
            style={{
              transform: `scale(${scale})`,
              transformOrigin: `${origin.x}% ${origin.y}%`,
              transition: 'transform 0.2s ease-out',
              imageRendering: scale > 1 ? 'crisp-edges' : 'auto',
            }}
          />
        </div>
      </div>
    </dialog>,
    document.body
  );
};

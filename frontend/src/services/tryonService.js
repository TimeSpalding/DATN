import apiClient from "./apiClient";

const TRYON_HISTORY_STORAGE_KEY = 'latelier_tryon_history';

const INITIAL_TRYON_HISTORY = [
  {
    id: 'tryon-hist-01',
    createdAt: '2026-09-27T10:15:00Z',
    category: 'upper',
    personImageUrl: '/samples/model-1.jpg',
    clothImageUrl: '/samples/cloth-1.jpg',
    resultImageUrl: '/samples/model-1.jpg',
    processingTimeMs: 14200,
  }
];

const getStoredTryOnHistory = () => {
  try {
    const raw = localStorage.getItem(TRYON_HISTORY_STORAGE_KEY);
    if (!raw) {
      localStorage.setItem(TRYON_HISTORY_STORAGE_KEY, JSON.stringify(INITIAL_TRYON_HISTORY));
      return INITIAL_TRYON_HISTORY;
    }
    return JSON.parse(raw);
  } catch {
    return INITIAL_TRYON_HISTORY;
  }
};

const ALLOWED_IMAGE_MIME_TYPES = new Set(['image/jpeg', 'image/jpg', 'image/png', 'image/webp']);
const ALLOWED_IMAGE_EXTENSIONS = new Set(['jpg', 'jpeg', 'png', 'webp']);
const MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024; // 10MB

const SECURITY_ERROR_CODES = new Set([
  'FILE_TOO_LARGE',
  'UNSUPPORTED_IMAGE_TYPE',
  'INVALID_IMAGE_SIGNATURE',
  'MALICIOUS_IMAGE_PAYLOAD',
  'UNSAFE_FILENAME',
  'IMAGE_DIMENSIONS_EXCEEDED',
  'CORRUPTED_IMAGE',
  'ACCESS_DENIED',
]);

/**
 * Kiểm tra sơ bộ tệp ảnh phía client trước khi tải lên.
 * Vẫn giữ nguyên kiểm tra đa tầng (Magic Bytes, Pixel Flood, EXIF) ở Backend.
 */
export const validateTryOnUploadFile = (file) => {
  if (!(file instanceof File)) return;

  if (file.size <= 0) {
    throw new Error('Tệp ảnh rỗng hoặc không hợp lệ.');
  }
  if (file.size > MAX_UPLOAD_SIZE_BYTES) {
    throw new Error('Dung lượng ảnh vượt quá giới hạn an toàn 10MB.');
  }

  const name = file.name || '';
  if (name.includes('..') || name.includes('/') || name.includes('\\') || name.includes('\0') || name.toLowerCase().includes('%00')) {
    throw new Error('Tên tệp chứa ký tự đường dẫn không an toàn.');
  }

  const dotIdx = name.lastIndexOf('.');
  if (dotIdx >= 0) {
    const ext = name.slice(dotIdx + 1).toLowerCase();
    if (!ALLOWED_IMAGE_EXTENSIONS.has(ext)) {
      throw new Error('Định dạng không được hỗ trợ. Chỉ chấp nhận ảnh JPG, PNG hoặc WebP.');
    }
  }

  if (file.type && !ALLOWED_IMAGE_MIME_TYPES.has(file.type.toLowerCase())) {
    throw new Error('Loại tệp không hợp lệ. Chỉ chấp nhận ảnh JPG, PNG hoặc WebP.');
  }
};

/**
 * Gửi ảnh người + ảnh trang phục lên backend để thử đồ AI với cơ chế fallback thông minh.
 * Các lỗi bảo mật/dữ liệu đầu vào (400 security, 403, 413, 415) sẽ bị chặn thẳng thay vì chạy giả lập.
 * @param {File|string} personImage
 * @param {File|string} clothImage
 * @param {string} category - "upper" | "lower" | "overall"
 * @param {string} [presetResultUrl] - URL ảnh kết quả nếu chọn mẫu sẵn
 * @returns {Promise<{data: {historyId, resultImageUrl, category, processingTimeMs, createdAt}}>}
 */
export const requestTryOn = async ({ personImage, clothImage, category = "upper", presetResultUrl = null }) => {
  if (personImage instanceof File) validateTryOnUploadFile(personImage);
  if (clothImage instanceof File) validateTryOnUploadFile(clothImage);

  // Chỉ gọi API thực khi cả 2 đầu vào là File upload thực tế
  if (personImage instanceof File && clothImage instanceof File) {
    try {
      const formData = new FormData();
      formData.append("person_image", personImage);
      formData.append("cloth_image", clothImage);
      formData.append("category", category);

      const response = await apiClient.post("/tryon", formData, {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 130000,
      });

      if (response?.data?.data?.resultImageUrl) {
        return response.data;
      }
    } catch (error) {
      const status = error?.response?.status;
      const errCode = error?.response?.data?.error?.code;
      const backendMsg = error?.response?.data?.error?.message || error?.response?.data?.detail;

      if (status === 413 || status === 415 || status === 403 || SECURITY_ERROR_CODES.has(errCode)) {
        throw new Error(backendMsg || 'Tệp tải lên bị từ chối bởi bộ lọc an toàn bảo mật.');
      }

      console.warn("Backend try-on API unavailable or returned non-security error, using studio simulation mode:", error?.message);
    }
  }

  // Fallback / Studio Simulation mode:
  // Simulates a realistic AI processing delay (2.5s)
  await new Promise((resolve) => setTimeout(resolve, 2500));

  // Determine fallback image based on model & garment
  let simulatedResult = presetResultUrl;
  if (!simulatedResult) {
    if (category === 'overall') {
      simulatedResult = 'https://images.unsplash.com/photo-1572804013309-59a88b7e92f1?auto=format&fit=crop&w=800&q=80';
    } else if (category === 'lower') {
      simulatedResult = 'https://images.unsplash.com/photo-1624378439575-d8705ad7ae80?auto=format&fit=crop&w=800&q=80';
    } else {
      // Upper
      simulatedResult = '/samples/model-1.jpg';
    }
  }

  const historyItem = {
    id: `tryon-${Date.now()}`,
    createdAt: new Date().toISOString(),
    category,
    personImageUrl: typeof personImage === 'string' ? personImage : '/samples/model-1.jpg',
    clothImageUrl: typeof clothImage === 'string' ? clothImage : '/samples/cloth-1.jpg',
    resultImageUrl: simulatedResult,
    processingTimeMs: 12500,
  };

  const history = getStoredTryOnHistory();
  history.unshift(historyItem);
  localStorage.setItem(TRYON_HISTORY_STORAGE_KEY, JSON.stringify(history));

  return {
    success: true,
    data: historyItem,
  };
};

/**
 * Lấy lịch sử thử đồ của user hiện tại.
 */
export const getTryOnHistory = async ({ page = 0, size = 20 } = {}) => {
  try {
    const response = await apiClient.get("/tryon/history", { params: { page, size } });
    if (response?.data) return response.data;
  } catch (err) {
    // fallback
  }

  const history = getStoredTryOnHistory();
  const start = page * size;
  const results = history.slice(start, start + size);

  return {
    success: true,
    data: {
      results,
      page,
      size,
      total: history.length,
      last: start + size >= history.length,
    }
  };
};

/**
 * Xóa một record lịch sử thử đồ.
 */
export const deleteTryOnHistory = async (historyId) => {
  try {
    await apiClient.delete(`/tryon/history/${historyId}`);
  } catch (error) {
    if (error?.response?.status === 403) {
      throw new Error(error?.response?.data?.error?.message || 'Bạn không có quyền xóa bản ghi lịch sử này.');
    }
  }

  const history = getStoredTryOnHistory().filter((h) => h.id !== historyId);
  localStorage.setItem(TRYON_HISTORY_STORAGE_KEY, JSON.stringify(history));
  return { success: true };
};

import apiClient from "./apiClient";

const TRYON_HISTORY_STORAGE_KEY = 'latelier_tryon_history';
const POLL_INTERVAL_MS = 2000;
const DEFAULT_POLL_TIMEOUT_MS = 180000;

const INITIAL_TRYON_HISTORY = [
  {
    id: 'tryon-hist-01',
    createdAt: '2026-09-27T10:15:00Z',
    category: 'upper',
    status: 'COMPLETED',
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

const isAbortError = (error, signal) =>
  Boolean(signal?.aborted) || error?.name === 'AbortError' || error?.code === 'ERR_CANCELED';

const extractBackendErrorMessage = (error, fallbackMessage) =>
  error?.response?.data?.error?.message ||
  error?.response?.data?.detail ||
  error?.message ||
  fallbackMessage;

const sleepWithSignal = (ms, signal) =>
  new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Đã hủy yêu cầu thử đồ', 'AbortError'));
      return;
    }

    const onAbort = () => {
      clearTimeout(timerId);
      reject(new DOMException('Đã hủy yêu cầu thử đồ', 'AbortError'));
    };

    const timerId = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);

    signal?.addEventListener('abort', onAbort, { once: true });
  });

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
 * Poll trạng thái job thử đồ bất đồng bộ từ GET /tryon/jobs/{jobId} mỗi 2000ms.
 */
export const pollTryOnJob = async (
  jobId,
  {
    onStatusChange = null,
    signal = null,
    pollTimeoutMs = DEFAULT_POLL_TIMEOUT_MS,
    pollIntervalMs = POLL_INTERVAL_MS,
    initialData = null,
  } = {}
) => {
  if (!jobId) {
    throw new Error('Không tìm thấy mã công việc thử đồ (jobId).');
  }

  onStatusChange?.(initialData?.status || 'QUEUED', initialData);
  const deadline = Date.now() + pollTimeoutMs;

  while (Date.now() < deadline) {
    await sleepWithSignal(pollIntervalMs, signal);

    let pollResponse;
    try {
      pollResponse = await apiClient.get(`/tryon/jobs/${encodeURIComponent(jobId)}`, { signal });
    } catch (error) {
      if (isAbortError(error, signal)) {
        throw error;
      }
      const msg = extractBackendErrorMessage(error, 'Không thể kiểm tra trạng thái phiên thử đồ.');
      throw new Error(msg, { cause: error });
    }

    const jobData = pollResponse?.data?.data;
    const status = jobData?.status || 'QUEUED';
    onStatusChange?.(status, jobData);

    if (status === 'COMPLETED') {
      if (jobData?.resultImageUrl) {
        return pollResponse.data;
      }
      throw new Error('Phiên thử đồ đã hoàn tất nhưng không tìm thấy ảnh kết quả. Vui lòng thử lại hoặc kiểm tra nhật ký thử đồ.');
    }

    if (status === 'FAILED') {
      throw new Error(jobData?.errorMessage || 'Quá trình thử đồ thất bại. Vui lòng kiểm tra ảnh đầu vào và thử lại.');
    }
  }

  throw new Error('Phiên thử đồ vượt quá thời gian chờ phản hồi. Vui lòng kiểm tra lại trong nhật ký thử đồ.');
};

/**
 * Gửi ảnh người + ảnh trang phục lên backend để thử đồ AI bất đồng bộ qua RabbitMQ.
 * Hỗ trợ cả phản hồi có sẵn resultImageUrl hoặc HTTP 202 kèm jobId để polling.
 */
export const requestTryOn = async ({
  personImage,
  clothImage,
  category = "upper",
  presetResultUrl = null,
  onStatusChange = null,
  signal = null,
  pollTimeoutMs = DEFAULT_POLL_TIMEOUT_MS,
}) => {
  if (personImage instanceof File) validateTryOnUploadFile(personImage);
  if (clothImage instanceof File) validateTryOnUploadFile(clothImage);

  // Khi cả 2 đầu vào là File upload thực tế: gọi API backend thật và không fallback giả lập nếu lỗi
  if (personImage instanceof File && clothImage instanceof File) {
    let response;
    try {
      const formData = new FormData();
      formData.append("person_image", personImage);
      formData.append("cloth_image", clothImage);
      formData.append("category", category);

      response = await apiClient.post("/tryon", formData, {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 30000,
        signal,
      });
    } catch (error) {
      if (isAbortError(error, signal)) {
        throw error;
      }
      const status = error?.response?.status;
      const errCode = error?.response?.data?.error?.code;
      const backendMsg = extractBackendErrorMessage(error, '');

      if (status === 401) {
        throw new Error('Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại để sử dụng phòng thử đồ.', { cause: error });
      }
      if (status === 400) {
        throw new Error(backendMsg || 'Ảnh đầu vào không hợp lệ. Vui lòng chọn ảnh chân dung và trang phục định dạng JPG, PNG hoặc WebP.', { cause: error });
      }
      if (status === 413 || status === 415 || status === 403 || SECURITY_ERROR_CODES.has(errCode)) {
        throw new Error(backendMsg || 'Tệp tải lên bị từ chối bởi bộ lọc an toàn bảo mật.', { cause: error });
      }
      if (status === 503 || errCode === 'AI_QUEUE_UNAVAILABLE') {
        throw new Error(backendMsg || 'Hàng đợi xử lý AI hiện đang tạm gián đoạn. Vui lòng thử lại sau.', { cause: error });
      }
      throw new Error(backendMsg || 'Không thể gửi yêu cầu thử đồ tới máy chủ.', { cause: error });
    }

    const payload = response?.data?.data;
    if (payload?.status === 'FAILED') {
      throw new Error(payload?.errorMessage || 'Quá trình thử đồ thất bại. Vui lòng thử lại.');
    }
    if (payload?.resultImageUrl && (!payload?.status || payload.status === 'COMPLETED')) {
      onStatusChange?.('COMPLETED', payload);
      return response.data;
    }

    if (payload?.jobId) {
      return pollTryOnJob(payload.jobId, {
        onStatusChange,
        signal,
        pollTimeoutMs,
        initialData: payload,
      });
    }

    throw new Error('Máy chủ không trả về mã công việc hoặc ảnh kết quả thử đồ.');
  }

  // Chế độ mô phỏng cho ảnh mẫu có sẵn trên Studio (preset strings)
  onStatusChange?.('PROCESSING', null);
  await sleepWithSignal(2500, signal);

  let simulatedResult = presetResultUrl;
  if (!simulatedResult) {
    if (category === 'overall') {
      simulatedResult = 'https://images.unsplash.com/photo-1572804013309-59a88b7e92f1?auto=format&fit=crop&w=800&q=80';
    } else if (category === 'lower') {
      simulatedResult = 'https://images.unsplash.com/photo-1624378439575-d8705ad7ae80?auto=format&fit=crop&w=800&q=80';
    } else {
      simulatedResult = '/samples/model-1.jpg';
    }
  }

  const historyItem = {
    id: `tryon-${Date.now()}`,
    createdAt: new Date().toISOString(),
    category,
    status: 'COMPLETED',
    personImageUrl: typeof personImage === 'string' ? personImage : '/samples/model-1.jpg',
    clothImageUrl: typeof clothImage === 'string' ? clothImage : '/samples/cloth-1.jpg',
    resultImageUrl: simulatedResult,
    processingTimeMs: 12500,
  };

  const history = getStoredTryOnHistory();
  history.unshift(historyItem);
  localStorage.setItem(TRYON_HISTORY_STORAGE_KEY, JSON.stringify(history));
  onStatusChange?.('COMPLETED', historyItem);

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
  } catch {
    // fallback localStorage chỉ khi offline/demo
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
      throw new Error(error?.response?.data?.error?.message || 'Bạn không có quyền xóa bản ghi lịch sử này.', { cause: error });
    }
    throw new Error(extractBackendErrorMessage(error, 'Không thể xóa bản ghi lịch sử thử đồ.'), { cause: error });
  }

  const history = getStoredTryOnHistory().filter((h) => h.id !== historyId);
  localStorage.setItem(TRYON_HISTORY_STORAGE_KEY, JSON.stringify(history));
  return { success: true };
};

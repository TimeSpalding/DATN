import apiClient, { extractApiErrorMessage } from "./apiClient";

const TRYON_HISTORY_STORAGE_KEY = 'latelier_tryon_history';
const USE_MOCK_TRYON = import.meta.env.VITE_USE_MOCK_SEARCH_RESULTS === 'true';
const POLL_INTERVAL_MS = 2000;
const DEFAULT_POLL_TIMEOUT_MS = 300000;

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

    if (status === 'CANCELLED') {
      const cancelError = new Error(jobData?.errorMessage || 'Phiên thử đồ đã được hủy.');
      cancelError.isCancelled = true;
      throw cancelError;
    }
  }

  throw new Error('Phiên thử đồ vượt quá thời gian chờ phản hồi. Vui lòng kiểm tra lại trong nhật ký thử đồ.');
};

const IMAGE_EXTENSION_BY_MIME = {
  'image/jpeg': 'jpg',
  'image/jpg': 'jpg',
  'image/png': 'png',
  'image/webp': 'webp',
};

const detectMimeFromMagicBytes = async (blob) => {
  try {
    const buf = new Uint8Array(await blob.slice(0, 12).arrayBuffer());
    if (buf.length >= 3 && buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) {
      return 'image/jpeg';
    }
    if (buf.length >= 8 && buf[0] === 0x89 && buf[1] === 0x50 && buf[2] === 0x4e && buf[3] === 0x47) {
      return 'image/png';
    }
    if (
      buf.length >= 12 &&
      buf[0] === 0x52 && buf[1] === 0x49 && buf[2] === 0x46 && buf[3] === 0x46 &&
      buf[8] === 0x57 && buf[9] === 0x45 && buf[10] === 0x42 && buf[11] === 0x50
    ) {
      return 'image/webp';
    }
  } catch {
    return '';
  }
  return '';
};

const prepareTryOnImage = async (image, label, filename, signal = null) => {
  if (image instanceof File) {
    validateTryOnUploadFile(image);
    return image;
  }
  if (typeof image !== 'string' || !image.trim()) {
    throw new Error(`Vui lòng chọn ${label}.`);
  }

  let blob;
  try {
    const fetchSignal = signal
      ? AbortSignal.any([signal, AbortSignal.timeout(15000)])
      : AbortSignal.timeout(15000);
    const response = await fetch(image, {
      headers: { Accept: 'image/jpeg, image/png, image/webp' },
      signal: fetchSignal,
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    blob = await response.blob();
  } catch (error) {
    if (isAbortError(error, signal)) {
      throw error;
    }
    throw new Error(`Không tải được ${label} đã chọn. Hãy thử lại hoặc tải ảnh từ máy.`, { cause: error });
  }

  let normalizedMime = (blob.type || '').split(';')[0].trim().toLowerCase();
  if (!IMAGE_EXTENSION_BY_MIME[normalizedMime]) {
    normalizedMime = await detectMimeFromMagicBytes(blob);
  }
  const extension = IMAGE_EXTENSION_BY_MIME[normalizedMime];
  if (!extension) throw new Error(`${label} phải có định dạng JPG, PNG hoặc WebP.`);
  const file = new File([blob], `${filename}.${extension}`, { type: normalizedMime });
  validateTryOnUploadFile(file);
  return file;
};

/**
 * Tải ảnh thử đồ riêng tư (person / cloth / result) thông qua API có xác thực JWT.
 * Cần dùng thay cho URL MinIO trực tiếp vì nhánh tryon/* chặn truy cập ẩn danh (403).
 */
export const fetchPrivateTryOnImageBlob = async (historyId, imageType = 'result', signal = null) => {
  if (!historyId) {
    throw new Error('Không tìm thấy mã lịch sử thử đồ.');
  }
  const response = await apiClient.get(
    `/tryon/history/${encodeURIComponent(historyId)}/image/${encodeURIComponent(imageType)}`,
    {
      responseType: 'blob',
      signal,
    }
  );
  return response.data;
};

/**
 * Gửi ảnh người + ảnh trang phục lên backend để thử đồ AI bất đồng bộ qua RabbitMQ.
 * Tự động chuyển cả ảnh mẫu URL lẫn tệp tải lên thành File hợp lệ và hỗ trợ polling HTTP 202.
 */
export const requestTryOn = async ({
  personImage,
  clothImage,
  category = 'upper',
  onStatusChange = null,
  onJobCreated = null,
  signal = null,
  pollTimeoutMs = DEFAULT_POLL_TIMEOUT_MS,
}) => {
  const [person, cloth] = await Promise.all([
    prepareTryOnImage(personImage, 'ảnh người mẫu', 'person', signal),
    prepareTryOnImage(clothImage, 'ảnh trang phục', 'cloth', signal),
  ]);

  let response;
  try {
    const formData = new FormData();
    formData.append('person_image', person);
    formData.append('cloth_image', cloth);
    formData.append('category', category);

    response = await apiClient.post('/tryon', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 130000,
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
    throw new Error(backendMsg || 'Thử đồ chưa hoàn tất. Vui lòng thử lại sau.', { cause: error });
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
    onJobCreated?.(payload.jobId, payload);
    return pollTryOnJob(payload.jobId, {
      onStatusChange,
      signal,
      pollTimeoutMs,
      initialData: payload,
    });
  }

  throw new Error('Máy chủ chưa trả về mã công việc hoặc ảnh thử đồ. Vui lòng thử lại.');
};

/**
 * Gửi yêu cầu hủy job thử đồ đang chờ hoặc đang xử lý.
 */
export const cancelTryOnJob = async (jobId) => {
  if (!jobId) {
    throw new Error('Không tìm thấy mã công việc thử đồ để hủy.');
  }
  try {
    const response = await apiClient.post(`/tryon/jobs/${encodeURIComponent(jobId)}/cancel`);
    return response.data;
  } catch (error) {
    throw new Error(extractBackendErrorMessage(error, 'Không thể hủy phiên thử đồ.'), { cause: error });
  }
};

/**
 * Lấy lịch sử thử đồ của user hiện tại.
 */
export const getTryOnHistory = async ({ page = 0, size = 20 } = {}) => {
  if (!USE_MOCK_TRYON) {
    try {
      const response = await apiClient.get("/tryon/history", { params: { page, size } });
      if (response?.data) return response.data;
      throw new Error('Không thể tải lịch sử thử đồ.');
    } catch (err) {
      throw new Error(extractApiErrorMessage(err, 'Không thể tải lịch sử thử đồ.'), { cause: err });
    }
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
  if (!USE_MOCK_TRYON) {
    try {
      await apiClient.delete(`/tryon/history/${historyId}`);
      return { success: true };
    } catch (error) {
      if (error?.response?.status === 403) {
        throw new Error(error?.response?.data?.error?.message || 'Bạn không có quyền xóa bản ghi lịch sử này.', { cause: error });
      }
      throw new Error(extractApiErrorMessage(error, 'Không thể xóa bản ghi lịch sử thử đồ.'), { cause: error });
    }
  }

  const history = getStoredTryOnHistory().filter((h) => h.id !== historyId);
  localStorage.setItem(TRYON_HISTORY_STORAGE_KEY, JSON.stringify(history));
  return { success: true };
};

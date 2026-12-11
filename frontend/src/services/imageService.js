import apiClient from "./apiClient";
import { API_BASE_URL } from "../config/constants";

const UPLOAD_CHUNK_SIZE = 50;

const unwrapUploadResponse = (response) => response.data?.data || response.data || [];

export const getImageBlob = async (imageId) => {
  const response = await apiClient.get(`/images/${imageId}`, {
    responseType: "blob",
  });

  return response.data;
};

export const getImageUrl = async (imageId) => {
  const response = await apiClient.get(`/images/${imageId}/url`);
  return response.data?.url || response.data?.data?.url || "";
};

export const uploadImages = async (files, { signal, onProgress } = {}) => {
  const uploadedImages = [];
  const totalCount = files.length;
  const totalChunks = Math.max(1, Math.ceil(totalCount / UPLOAD_CHUNK_SIZE));
  let uploadedChunks = 0;

  for (let startIndex = 0; startIndex < totalCount; startIndex += UPLOAD_CHUNK_SIZE) {
    if (signal?.aborted) {
      throw new DOMException("Đã hủy tải ảnh lên", "AbortError");
    }

    const formData = new FormData();
    const chunk = files.slice(startIndex, startIndex + UPLOAD_CHUNK_SIZE);

    chunk.forEach((file) => {
      formData.append("files", file);
    });

    const response = await apiClient.post("/images/upload", formData, {
      headers: {
        "Content-Type": "multipart/form-data",
      },
      timeout: 60000,
      signal,
    });

    const chunkResult = unwrapUploadResponse(response);
    uploadedImages.push(...chunkResult);
    uploadedChunks += 1;

    onProgress?.({
      uploadedChunks,
      totalChunks,
      uploadedCount: Math.min(startIndex + chunk.length, totalCount),
      totalCount,
    });
  }

  return uploadedImages;
};

export const getTrashImageApiUrl = (imageId) => {
  if (!imageId) return "";
  return `${API_BASE_URL}/images/trash/${imageId}`;
};

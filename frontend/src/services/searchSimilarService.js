import apiClient from "./apiClient";

const SEARCH_TIMEOUT_MS = 30000;

export const searchSimilarImages = async (imageId, page = 1, pageSize = 20, limit = 100, signal) => {
  try {
    const response = await apiClient.post(
      `/search/image/similar`,
      { imageId },
      {
        params: {
          page,
          pageSize,
          limit,
        },
        signal,
        timeout: SEARCH_TIMEOUT_MS,
      }
    );
    return response.data;
  } catch (error) {
    if (error?.name !== "AbortError" && error?.code !== "ERR_CANCELED") {
      console.error("Lỗi search tương tự:", error);
    }
    throw error;
  }
};

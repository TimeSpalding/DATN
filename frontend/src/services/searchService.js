import apiClient from "./apiClient";

export const searchByText = async ({ query, mode, page = 1, pageSize, size = 20, limit = 100 }) => {
  const response = await apiClient.get("/search/text", {
    params: {
      q: query,
      mode,
      page,
      pageSize: pageSize ?? size,
      limit,
    },
  });

  return response.data;
};

export const searchByImage = async ({ image, page = 1, pageSize, size = 20, limit = 100 }) => {
  const formData = new FormData();
  formData.append("image", image);

  const response = await apiClient.post("/search/image", formData, {
    params: {
      page,
      pageSize: pageSize ?? size,
      limit,
    },
    headers: {
      "Content-Type": "multipart/form-data",
    },
  });

  return response.data;
};

export const searchByComposed = async ({
  image,
  imageId,
  modificationText,
  imageWeight = 0.6,
  page = 1,
  pageSize,
  size = 20,
  limit = 100,
}) => {
  const formData = new FormData();
  if (image) {
    formData.append("image", image);
  }
  if (imageId) {
    formData.append("imageId", imageId);
  }
  formData.append("text", modificationText);
  if (imageWeight !== undefined && imageWeight !== null) {
    formData.append("imageWeight", imageWeight);
  }

  const response = await apiClient.post("/search/composed", formData, {
    params: {
      page,
      pageSize: pageSize ?? size,
      limit,
    },
    headers: {
      "Content-Type": "multipart/form-data",
    },
  });

  return response.data;
};


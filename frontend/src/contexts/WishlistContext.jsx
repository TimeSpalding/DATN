import { createContext, useContext, useState, useEffect } from 'react';

const WishlistContext = createContext();
const WISHLIST_STORAGE_KEY = 'latelier_wishlist';
const USE_MOCK_CATALOG = import.meta.env.VITE_USE_MOCK_SEARCH_RESULTS === 'true';

const sanitizeWishlistIds = (rawItems) => {
  if (!Array.isArray(rawItems)) return [];
  const seen = new Set();
  const result = [];
  for (const item of rawItems) {
    if (item === null || item === undefined || item === '') continue;
    if (!USE_MOCK_CATALOG && !/^\d+$/.test(String(item))) {
      // Bỏ qua các slug mock cũ không tồn tại trong cơ sở dữ liệu sản phẩm thật
      continue;
    }
    const key = String(item);
    if (!seen.has(key)) {
      seen.add(key);
      result.push(/^\d+$/.test(key) ? Number(key) : item);
    }
  }
  return result;
};

export const WishlistProvider = ({ children }) => {
  const [wishlistItems, setWishlistItems] = useState(() => {
    try {
      const saved = localStorage.getItem(WISHLIST_STORAGE_KEY);
      return saved ? sanitizeWishlistIds(JSON.parse(saved)) : [];
    } catch {
      return [];
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem(WISHLIST_STORAGE_KEY, JSON.stringify(wishlistItems));
    } catch (e) {
      console.error('Failed to save wishlist', e);
    }
  }, [wishlistItems]);

  const toggleWishlist = (productId) => {
    const targetKey = String(productId);
    setWishlistItems((prev) => {
      if (prev.some((id) => String(id) === targetKey)) {
        return prev.filter((id) => String(id) !== targetKey);
      }
      return [...prev, /^\d+$/.test(targetKey) ? Number(targetKey) : productId];
    });
  };

  const isInWishlist = (productId) =>
    wishlistItems.some((id) => String(id) === String(productId));

  return (
    <WishlistContext.Provider
      value={{
        wishlistItems,
        wishlistCount: wishlistItems.length,
        toggleWishlist,
        isInWishlist,
      }}
    >
      {children}
    </WishlistContext.Provider>
  );
};

// eslint-disable-next-line react-refresh/only-export-components
export const useWishlist = () => {
  const context = useContext(WishlistContext);
  if (!context) {
    throw new Error('useWishlist must be used within a WishlistProvider');
  }
  return context;
};

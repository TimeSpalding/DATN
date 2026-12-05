import { Suspense, lazy } from 'react';
import { Routes, Route } from 'react-router-dom';
import MainLayout from '../layouts/MainLayout';
import AuthLayout from '../layouts/AuthLayout';
import AdminLayout from '../layouts/AdminLayout';

import AdminRoute from './AdminRoute';
import ProtectedRoute from './ProtectedRoute';

// Public & Customer Store Pages (route-level code splitting)
const Home = lazy(() => import('../pages/Home'));
const Catalog = lazy(() => import('../pages/Catalog'));
const ProductDetail = lazy(() => import('../pages/ProductDetail'));
const Cart = lazy(() => import('../pages/Cart'));
const Checkout = lazy(() => import('../pages/Checkout'));
const OrderSuccess = lazy(() => import('../pages/OrderSuccess'));
const Orders = lazy(() => import('../pages/Orders'));
const TryOn = lazy(() => import('../pages/TryOn'));
const AboutStory = lazy(() => import('../pages/AboutStory'));
const SearchResult = lazy(() =>
  import('../pages/SearchResult').then((m) => ({ default: m.SearchResult }))
);
const BookMark = lazy(() =>
  import('../pages/BookMark').then((m) => ({ default: m.BookMark }))
);
const BookmarkTrash = lazy(() =>
  import('../pages/BookmarkTrash').then((m) => ({ default: m.BookmarkTrash }))
);
const SearchHistory = lazy(() =>
  import('../pages/SearchHistory').then((m) => ({ default: m.SearchHistory }))
);
const Login = lazy(() =>
  import('../pages/Login').then((m) => ({ default: m.Login }))
);
const Register = lazy(() =>
  import('../pages/Register').then((m) => ({ default: m.Register }))
);

// Admin Portal Pages
const AdminDashboard = lazy(() => import('../pages/admin/AdminDashboard'));
const AdminProducts = lazy(() => import('../pages/admin/AdminProducts'));
const AdminOrders = lazy(() => import('../pages/admin/AdminOrders'));
const AdminIndexing = lazy(() =>
  import('../pages/admin/AdminIndexing').then((m) => ({ default: m.AdminIndexing }))
);
const AdminUser = lazy(() =>
  import('../pages/admin/AdminUser').then((m) => ({ default: m.AdminUser }))
);
const AdminJobDetail = lazy(() =>
  import('../pages/admin/AdminJobDetail').then((m) => ({ default: m.AdminJobDetail }))
);
const AdminTrash = lazy(() =>
  import('../pages/admin/AdminTrash').then((m) => ({ default: m.AdminTrash }))
);

const RouteLoadingFallback = () => (
  <div className="min-h-[60vh] flex items-center justify-center bg-[#FAF8F5]">
    <div className="flex flex-col items-center gap-3">
      <div className="w-7 h-7 border border-[#161514] border-t-transparent animate-spin" />
      <span className="text-[10px] uppercase tracking-[0.2em] text-[#8C8476]">
        Đang tải trang...
      </span>
    </div>
  </div>
);

export default function AppRoutes() {
  return (
    <Suspense fallback={<RouteLoadingFallback />}>
      <Routes>
      {/* Auth Pages */}
      <Route
        path="/login"
        element={
          <AuthLayout>
            <Login />
          </AuthLayout>
        }
      />
      <Route
        path="/register"
        element={
          <AuthLayout>
            <Register />
          </AuthLayout>
        }
      />

      {/* Public Storefront & E-Commerce Pages */}
      <Route
        path="/"
        element={
          <MainLayout>
            <Home />
          </MainLayout>
        }
      />
      <Route
        path="/catalog"
        element={
          <MainLayout>
            <Catalog />
          </MainLayout>
        }
      />
      <Route
        path="/products/:id"
        element={
          <MainLayout>
            <ProductDetail />
          </MainLayout>
        }
      />
      <Route
        path="/cart"
        element={
          <MainLayout>
            <Cart />
          </MainLayout>
        }
      />
      <Route
        path="/checkout"
        element={
          <MainLayout>
            <Checkout />
          </MainLayout>
        }
      />
      <Route
        path="/order-success/:orderId"
        element={
          <MainLayout>
            <OrderSuccess />
          </MainLayout>
        }
      />
      <Route
        path="/orders"
        element={
          <MainLayout>
            <Orders />
          </MainLayout>
        }
      />
      <Route
        path="/try-on"
        element={
          <MainLayout>
            <TryOn />
          </MainLayout>
        }
      />
      <Route
        path="/search-result"
        element={
          <MainLayout>
            <SearchResult />
          </MainLayout>
        }
      />
      <Route
        path="/about"
        element={
          <MainLayout>
            <AboutStory />
          </MainLayout>
        }
      />

      {/* Member Protected Routes */}
      <Route element={<ProtectedRoute />}>
        <Route
          path="/bookmarks"
          element={
            <MainLayout>
              <BookMark />
            </MainLayout>
          }
        />
        <Route
          path="/bookmarks/trash"
          element={
            <MainLayout>
              <BookmarkTrash />
            </MainLayout>
          }
        />
        <Route
          path="/search-history"
          element={
            <MainLayout>
              <SearchHistory />
            </MainLayout>
          }
        />
      </Route>

      {/* Admin Portal Protected Routes */}
      <Route element={<AdminRoute />}>
        <Route
          path="/admin"
          element={
            <AdminLayout>
              <AdminDashboard />
            </AdminLayout>
          }
        />
        <Route
          path="/admin/products"
          element={
            <AdminLayout>
              <AdminProducts />
            </AdminLayout>
          }
        />
        <Route
          path="/admin/orders"
          element={
            <AdminLayout>
              <AdminOrders />
            </AdminLayout>
          }
        />
        <Route
          path="/admin/indexing"
          element={
            <AdminLayout>
              <AdminIndexing />
            </AdminLayout>
          }
        />
        <Route
          path="/admin/indexing/:jobId"
          element={
            <AdminLayout>
              <AdminJobDetail />
            </AdminLayout>
          }
        />
        <Route
          path="/admin/users"
          element={
            <AdminLayout>
              <AdminUser />
            </AdminLayout>
          }
        />
        <Route
          path="/admin/trash"
          element={
            <AdminLayout>
              <AdminTrash />
            </AdminLayout>
          }
        />
      </Route>
      </Routes>
    </Suspense>
  );
}

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    tailwindcss()
  ],
  build: {
    rolldownOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined;
          if (id.includes('react-dom') || id.includes('react-router') || /[/\\]react[/\\]/.test(id)) {
            return 'vendor-react';
          }
          if (id.includes('@tanstack')) {
            return 'vendor-query';
          }
          if (id.includes('lucide-react') || id.includes('react-icons')) {
            return 'vendor-icons';
          }
          if (id.includes('sweetalert2')) {
            return 'vendor-swal';
          }
          if (id.includes('axios') || id.includes('aos') || id.includes('react-image-crop') || id.includes('react-masonry-css') || id.includes('react-intersection-observer')) {
            return 'vendor-ui';
          }
          return 'vendor-misc';
        }
      }
    }
  },
  server: {
    proxy: {
      '/api': {
        target: 'http://localhost:8080',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, '')
      }
      // '/minio-proxy': {
      //   target: 'http://localhost:9000', 
      //   changeOrigin: false, 
      //   rewrite: (path) => path.replace(/^\/minio-proxy/, ''),
      //   configure: (proxy, _options) => {
      //     proxy.on('proxyReq', (proxyReq, req, res) => {
      //       proxyReq.setHeader('Host', 'minio:9000');
      //     });
      //   }
      // },
    }
  }
})

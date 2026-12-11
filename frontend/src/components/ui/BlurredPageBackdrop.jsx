import { useState } from 'react';

export default function BlurredPageBackdrop({
  imageSrc = '/samples/model-female-hero.jpg',
  variant = 'light',
  className = '',
  children,
}) {
  const [imgError, setImgError] = useState(false);

  const isStudio = variant === 'studio';

  return (
    <div className={`relative overflow-hidden bg-[#FAF8F5] ${className}`}>
      {/* Decorative blurred editorial background layer */}
      <div
        aria-hidden="true"
        className="pointer-events-none select-none absolute inset-0 z-0 overflow-hidden"
      >
        {!imgError && imageSrc && (
          <img
            src={imageSrc}
            alt=""
            onError={() => setImgError(true)}
            className={`h-full w-full object-cover object-center scale-105 ${
              isStudio
                ? 'blur-[20px] opacity-25'
                : 'blur-[18px] opacity-30'
            }`}
          />
        )}

        {isStudio ? (
          <div className="absolute inset-0 bg-gradient-to-b from-[#FAF8F5]/70 via-[#FAF8F5]/85 to-[#FAF8F5]" />
        ) : (
          <div className="absolute inset-0 bg-[#FAF8F5]/75" />
        )}
      </div>

      <div className="relative z-10 w-full">{children}</div>
    </div>
  );
}

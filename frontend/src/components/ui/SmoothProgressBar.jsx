import { useEffect, useState } from "react";

export const SmoothProgressBar = ({ jobId, actualProgress, status }) => {
  const [displayProgress, setDisplayProgress] = useState(actualProgress || 0);
  const isCompleted = actualProgress >= 100 || status === "COMPLETED";

  useEffect(() => {
    if (isCompleted) {
      return;
    }

    const interval = setInterval(() => {
      setDisplayProgress((prev) => {
        if (status === "COMPLETED") return 100;

        const diff = actualProgress - prev;

        if (diff > 0) {
          return prev + Math.max(diff / 10, 0.5);
        }

        const maxFakeProgress = Math.min(actualProgress + 3, 99);
        if (prev < maxFakeProgress) {
          return prev + 0.02;
        }
        return prev;
      });
    }, 50);

    return () => clearInterval(interval);
  }, [actualProgress, isCompleted, status]);

  const effectiveProgress = isCompleted ? 100 : Math.min(displayProgress, 99);
  const renderPercentage = isCompleted ? 100 : Math.floor(effectiveProgress);

  return (
    <div className="mb-4 overflow-hidden border border-[#E5E0D8] bg-white p-4">
      <div className="mb-2 flex items-center justify-between">
        <span className="text-xs font-semibold uppercase tracking-wider text-[#161514]">
          Tiến độ đồng bộ dữ liệu &bull; Mã tiến trình #{jobId}
        </span>
        <span className="text-xs font-bold text-[#C05A39]">
          {renderPercentage}%
        </span>
      </div>
      <div className="relative h-2 w-full overflow-hidden bg-[#F3EFE6]">
        <div
          className="absolute bottom-0 left-0 top-0 bg-[#161514] transition-all duration-75 ease-linear"
          style={{
            width: `${effectiveProgress}%`,
          }}
        />
      </div>
    </div>
  );
};

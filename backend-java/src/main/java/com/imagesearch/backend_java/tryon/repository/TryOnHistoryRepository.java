package com.imagesearch.backend_java.tryon.repository;

import com.imagesearch.backend_java.tryon.entity.TryOnHistory;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

import java.time.LocalDateTime;
import java.util.List;

@Repository
public interface TryOnHistoryRepository extends JpaRepository<TryOnHistory, Long> {

    Page<TryOnHistory> findByUserIdOrderByCreatedAtDesc(Long userId, Pageable pageable);

    List<TryOnHistory> findByUserId(Long userId);

    List<TryOnHistory> findByCreatedAtBefore(LocalDateTime threshold);

    long countByUserId(Long userId);

    void deleteByUserId(Long userId);
}

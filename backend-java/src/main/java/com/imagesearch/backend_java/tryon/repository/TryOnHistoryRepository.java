package com.imagesearch.backend_java.tryon.repository;

import com.imagesearch.backend_java.tryon.entity.TryOnHistory;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;
import org.springframework.stereotype.Repository;

import java.time.LocalDateTime;
import java.util.Collection;
import java.util.List;
import java.util.Optional;

@Repository
public interface TryOnHistoryRepository extends JpaRepository<TryOnHistory, Long> {

    Optional<TryOnHistory> findByJobId(String jobId);

    @Query("SELECT t FROM TryOnHistory t WHERE t.status IN :statuses AND t.createdAt < :threshold")
    List<TryOnHistory> findStaleActiveJobs(@Param("statuses") Collection<String> statuses,
                                           @Param("threshold") LocalDateTime threshold);

    Page<TryOnHistory> findByUserIdOrderByCreatedAtDesc(Long userId, Pageable pageable);

    List<TryOnHistory> findByUserId(Long userId);

    List<TryOnHistory> findByCreatedAtBefore(LocalDateTime threshold);

    long countByUserId(Long userId);

    void deleteByUserId(Long userId);
}

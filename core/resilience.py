"""恢复力模块

实现断路器模式，提高系统的容错能力和恢复性。
"""
from __future__ import annotations

import time
from enum import Enum
from typing import Any, Callable


class CircuitState(Enum):
    """断路器状态枚举
    
    CLOSED: 正常工作，请求可以通过
    OPEN: 熔断状态，请求被拦截
    HALF_OPEN: 半开状态，尝试恢复
    """
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """断路器
    
    实现断路器模式，防止级联故障。
    当错误率超过阈值时打开断路器，快速失败。
    """
    
    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        success_threshold: int = 2
    ):
        """初始化断路器
        
        参数：
            failure_threshold: 触发打开的失败次数阈值
            recovery_timeout: 从 OPEN 到 HALF_OPEN 的超时时间（秒）
            success_threshold: 在 HALF_OPEN 状态下成功次数阈值，达到后回到 CLOSED
        """
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.success_threshold = success_threshold
        
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time = None
    
    def call(self, func: Callable, *args, **kwargs) -> Any:
        """通过断路器执行函数
        
        参数：
            func: 要执行的函数
            *args: 位置参数
            **kwargs: 关键字参数
            
        返回：
            Any: 函数的返回值
            
        异常：
            RuntimeError: 如果断路器打开
        """
        # 检查状态转换
        self._check_state_transition()
        
        # 如果断路器打开，拒绝请求
        if self.state == CircuitState.OPEN:
            raise RuntimeError("Circuit breaker is OPEN")
        
        try:
            # 执行函数
            result = func(*args, **kwargs)
            # 标记成功
            self._on_success()
            return result
        except Exception as e:
            # 标记失败
            self._on_failure()
            raise e
    
    def _on_success(self) -> None:
        """处理成功的调用"""
        if self.state == CircuitState.HALF_OPEN:
            # 在 HALF_OPEN 状态下，计数成功次数
            self.success_count += 1
            if self.success_count >= self.success_threshold:
                # 成功次数达到阈值，关闭断路器
                self._close()
        elif self.state == CircuitState.CLOSED:
            # 在 CLOSED 状态下，重置失败计数
            self.failure_count = 0
    
    def _on_failure(self) -> None:
        """处理失败的调用"""
        self.failure_count += 1
        self.last_failure_time = time.time()
        
        if self.state == CircuitState.HALF_OPEN:
            # 在 HALF_OPEN 状态下失败，重新打开断路器
            self._open()
        elif self.state == CircuitState.CLOSED and self.failure_count >= self.failure_threshold:
            # 在 CLOSED 状态下失败次数达到阈值，打开断路器
            self._open()
    
    def _check_state_transition(self) -> None:
        """检查是否需要转换状态"""
        if self.state == CircuitState.OPEN:
            # 检查是否应该从 OPEN 转换到 HALF_OPEN
            if self.last_failure_time is not None:
                elapsed = time.time() - self.last_failure_time
                if elapsed >= self.recovery_timeout:
                    # 超时期满，转换到 HALF_OPEN 状态尝试恢复
                    self._half_open()

    def allow_request(self) -> bool:
        """检查当前是否允许请求通过（断路器打开时返回 False）"""
        self._check_state_transition()
        return self.state != CircuitState.OPEN

    def record_success(self) -> None:
        """记录一次成功调用"""
        self._on_success()

    def record_failure(self) -> None:
        """记录一次失败调用"""
        self._on_failure()
    
    def _open(self) -> None:
        """打开断路器"""
        self.state = CircuitState.OPEN
        self.success_count = 0
    
    def _half_open(self) -> None:
        """转换到半开状态"""
        self.state = CircuitState.HALF_OPEN
        self.success_count = 0
        self.failure_count = 0
    
    def _close(self) -> None:
        """关闭断路器"""
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.success_count = 0
        self.last_failure_time = None
    
    def get_state(self) -> CircuitState:
        """获取当前断路器状态
        
        返回：
            CircuitState: 当前状态
        """
        self._check_state_transition()
        return self.state
    
    def reset(self) -> None:
        """重置断路器"""
        self._close()


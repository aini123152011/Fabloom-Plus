"""四路独立的原始 TCP 转发，连接之间不保留串口数据。"""

import errno
import select
import socket

CHUNK = 256
LIMIT = 4096


class Channel:
    """管理一路串口的监听和活动连接。

    Attributes:
        serial: 非阻塞字节串口。
        allow_tx: 当前通道的独立回发许可。
        listener: 监听套接字。
        client: 当前客户端，空闲时为 None。
        outgoing: 发往客户端的有界内存缓冲。
        incoming: 尚未交给串口的一个数据块。
    """

    def __init__(self, serial, allow_tx, port, address="0.0.0.0"):
        """创建本路监听。

        Args:
            serial: 带 read、write、discard 的串口适配器。
            allow_tx: 是否允许向服务器回发。
            port: TCP 端口号，主机测试可用零自动分配。
            address: 本地绑定地址，默认监听所有接口。

        Raises:
            OSError: 套接字创建或绑定失败。
        """
        self.serial = serial
        self.allow_tx = allow_tx
        self.client = None
        self.outgoing = bytearray()
        self.incoming = b""
        self.listener = socket.socket()
        try:
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.setblocking(False)
            self.listener.bind((address, port))
            self.listener.listen(1)
        except OSError:
            self.listener.close()
            raise

    def disconnect(self):
        """断开客户端并释放双向队列，保留监听端。"""
        if self.client is not None:
            self.client.close()
            self.client = None
        self.outgoing = bytearray()
        self.incoming = b""

    def close(self):
        """链路或地址改变时回收本端口全部网络资源。"""
        self.disconnect()
        self.listener.close()

    def _accept(self):
        """拒绝同端口第二个客户端，新会话从当前接收位置开始。"""
        peer, _ = self.listener.accept()
        if self.client is not None:
            peer.close()
            return
        try:
            peer.setblocking(False)
            self.serial.discard()
        except OSError:
            peer.close()
            raise
        self.client = peer

    def _forward(self, readable):
        """限制每轮处理量，回发忙时由 TCP 接收窗口提供背压。

        Args:
            readable: 当前客户端是否有输入或已发送关闭通知。
        """
        if readable and not self.incoming:
            data = self.client.recv(CHUNK)
            if data == b"":
                self.disconnect()
                return
            if data and self.allow_tx:
                self.incoming = data
        if self.incoming:
            count = self.serial.write(self.incoming)
            if count:
                self.incoming = self.incoming[count:]
        block = self.serial.read(CHUNK)
        if block:
            if len(self.outgoing) + len(block) > LIMIT:
                self.disconnect()
                return
            self.outgoing.extend(block)
        if self.outgoing:
            sent = self.client.send(self.outgoing)
            if sent == 0:
                self.disconnect()
            elif sent:
                self.outgoing = self.outgoing[sent:]

    def step(self):
        """无等待地处理本路一次，短写和暂时忙保留尾部。

        Raises:
            OSError: 监听端失效，需要重建监听。
        """
        try:
            readers = [self.listener]
            if self.client is not None:
                readers.append(self.client)
            ready = select.select(readers, [], [], 0)[0]
            if self.listener in ready:
                self._accept()
            if self.client is not None:
                self._forward(self.client in ready)
            else:
                self.serial.discard()
        except OSError as exc:
            if exc.args[0] in (errno.EAGAIN, getattr(errno, "EWOULDBLOCK", errno.EAGAIN)):
                return
            if self.client is None:
                raise
            self.disconnect()

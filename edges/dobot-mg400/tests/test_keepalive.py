import socket

from dobot_core import Dobot


def test_keepalive_on_all_three_connections():
    with socket.create_server(("127.0.0.1", 0), backlog=3) as listener:
        host, port = listener.getsockname()
        bot = Dobot(host, dashboard_port=port, move_port=port, feed_port=port)
        try:
            for channel in (bot.dashboard, bot.move, bot.feed):
                sock = channel._socket
                assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) == 1
                assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE) == 30
        finally:
            bot.close()

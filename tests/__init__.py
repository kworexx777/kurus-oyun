import socket

_real_socket = socket.socket

def block_network():
    def guarded_socket(*args, **kwargs):
        raise RuntimeError("Test sırasında gerçek ağ erişimi engellendi! (socket.socket çağrıldı)")
    socket.socket = guarded_socket

def unblock_network():
    socket.socket = _real_socket

# Varsayılan olarak testler başladığında engelle (isteğe bağlı)
# block_network()

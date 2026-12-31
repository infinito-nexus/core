"""
Args:
    argv[1]: address a program of this server wants to listen on
"""

import socket
import sys

socket.socket().bind((sys.argv[1], 9000))

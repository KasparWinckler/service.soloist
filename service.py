# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Kaspar Winckler

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "resources", "lib"))

from soloist import service

service()

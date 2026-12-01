import argparse
import os
from pathlib import Path

import uvicorn


def main():
    parser = argparse.ArgumentParser(description='启动本机短线观察台')
    parser.add_argument('--port', type=int, default=8796)
    args = parser.parse_args()
    from .review_jobs import ReviewJobs
    from .auction_recorder import AuctionRecorder
    root = Path(os.environ.get('SHORT_TERM_DATA_DIR', Path(__file__).resolve().parents[1] / 'runtime')).expanduser()
    jobs = ReviewJobs(root)
    jobs.thread.start()
    auction = AuctionRecorder(root)
    auction.thread.start()
    try:
        uvicorn.run('short_term.app:create_app', factory=True, host='127.0.0.1', port=args.port, workers=1)
    finally:
        auction.close()
        jobs.close()


if __name__ == '__main__':
    main()

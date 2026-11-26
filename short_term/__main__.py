import argparse

import uvicorn


def main():
    parser = argparse.ArgumentParser(description='启动本机短线观察台')
    parser.add_argument('--port', type=int, default=8796)
    args = parser.parse_args()
    uvicorn.run('short_term.app:create_app', factory=True, host='127.0.0.1', port=args.port, workers=1)


if __name__ == '__main__':
    main()

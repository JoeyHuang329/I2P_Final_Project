from multiprocessing import freeze_support

if __name__ == '__main__':
    freeze_support()
    from coach.desktop import main
    raise SystemExit(main())

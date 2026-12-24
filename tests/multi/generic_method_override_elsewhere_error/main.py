from base import Base


class Mine(Base):
    def label[U](self, u: U) -> str:
        return "mine " + str(u)


def __main__() -> int:
    b: Base = Mine()
    print(b.label(1))
    return 0

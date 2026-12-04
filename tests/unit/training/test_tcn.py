"""The TCN's network (#27, T21; D-076).

One causal dilated filter layer per block, kernel 3, dilations 1, 2, 4, … until the reach
covers the window; a shortcut per block; dropout once, on the last day's output before the
head. The harness around it (windows, preparation, stopping, refit) is the LSTM's, tested in
`test_sequence.py` for both models.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from airwatch.training import sequence
from tests.unit.training.test_sequence import daily, small


def reach(dilations: tuple[int, ...]) -> int:
    return 1 + (sequence.KERNEL - 1) * sum(dilations)


def test_the_windows_of_d076_get_their_dilations() -> None:
    assert sequence.dilations(7) == (1, 2)
    assert sequence.dilations(14) == (1, 2, 4)
    assert sequence.dilations(28) == (1, 2, 4, 8)


@given(st.integers(min_value=1, max_value=400))
def test_the_reach_covers_the_window_with_the_fewest_blocks(window: int) -> None:
    d = sequence.dilations(window)
    assert d == tuple(2**i for i in range(len(d)))
    assert reach(d) >= window
    assert len(d) == 1 or reach(d[:-1]) < window


def positive(net: Any) -> Any:
    """Every weight and bias 0.1: with positive inputs every ReLU passes its signal, so a day
    within reach always moves the output (random weights can switch a path off)."""
    import torch  # noqa: PLC0415

    with torch.no_grad():
        for p in net.parameters():
            p.fill_(0.1)
    return net.eval()


@pytest.mark.lstm
@pytest.mark.parametrize("window", [7, 14, 28])
def test_the_last_day_reads_its_reach_and_nothing_older(window: int) -> None:
    """Fed more days than its reach, the forecast moves with each of the last `reach` days
    (the whole window) and with none before them."""
    import torch  # noqa: PLC0415  (only the lstm job may load it)

    span = reach(sequence.dilations(window))
    net = positive(sequence._tcn(5, 4, window))
    x = torch.rand(1, span + 5, 5) + 0.5
    with torch.no_grad():
        base = net(x)
        for day in range(span + 5):
            moved = x.clone()
            moved[0, day] += 1.0
            reached = day >= 5
            assert torch.equal(net(moved), base) is not reached, day


@pytest.mark.lstm
@pytest.mark.parametrize("window", [7, 14, 28])
def test_no_position_reads_a_later_one(window: int) -> None:
    """Causal: changing days after position k leaves every block's output up to k as it was."""
    import torch  # noqa: PLC0415

    torch.manual_seed(0)
    net = sequence._tcn(5, 4, window).eval()
    x = torch.randn(1, 5, window)
    with torch.no_grad():
        base = net.blocks(x)
        for k in range(window - 1):
            moved = x.clone()
            moved[..., k + 1 :] += 3.0
            assert torch.equal(net.blocks(moved)[..., : k + 1], base[..., : k + 1]), k


@pytest.mark.lstm
def test_dropout_is_applied_once_before_the_head() -> None:
    """Where the LSTM has it (D-076): none inside the blocks."""
    from torch import nn  # noqa: PLC0415

    net = sequence._tcn(5, 4, 28)
    drops = [m for m in net.modules() if isinstance(m, nn.Dropout)]
    assert drops == [net.drop]
    assert net.drop.p == sequence.DROPOUT
    assert len(net.blocks) == len(sequence.dilations(28))
    assert [b.conv.dilation[0] for b in net.blocks] == list(sequence.dilations(28))
    assert [b.conv.out_channels for b in net.blocks] == [4] * len(net.blocks)


@pytest.mark.lstm
def test_the_blocks_hold_no_randomness_while_training() -> None:
    """Dropout lives only before the head: in training mode the blocks' output repeats."""
    import torch  # noqa: PLC0415

    net = sequence._tcn(5, 4, 28).train()
    x = torch.rand(8, 5, 28)
    assert torch.equal(net.blocks(x), net.blocks(x))


@pytest.mark.lstm
def test_a_block_adds_its_input_to_its_filters_output() -> None:
    """The shortcut: with its filter zeroed, a block of equal widths passes its input through
    (then the ReLU)."""
    import torch  # noqa: PLC0415

    block = sequence._tcn(4, 4, 7).blocks[1]
    with torch.no_grad():
        block.conv.weight.zero_()
        block.conv.bias.zero_()
        x = torch.randn(2, 4, 9)
        assert torch.equal(block(x), torch.relu(x))


@pytest.mark.lstm
def test_each_forecaster_builds_its_own_network_at_its_sizes() -> None:
    from torch import nn  # noqa: PLC0415

    inputs = daily("2018-01-01", "2018-01-10")[["target_day", "monitor"]]
    tcn = small(inputs, "tcn", window=14, size=6)._network(5)
    assert [b.conv.dilation[0] for b in tcn.blocks] == [1, 2, 4]
    assert {b.conv.out_channels for b in tcn.blocks} == {6}
    assert not any(isinstance(m, nn.LSTM) for m in tcn.modules())
    lstm = small(inputs, "lstm", window=14, size=6)._network(5)
    assert (lstm.lstm.input_size, lstm.lstm.hidden_size) == (5, 6)

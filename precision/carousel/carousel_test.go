package consensus

import (
	"reflect"
	"testing"
)

func TestCarouselSelection(t *testing.T) {
	order := []int{6, 2, 0, 3, 1, 4, 5}
	voters := []int{0, 1, 2, 3, 5}
	history := []carouselHead{{4, 1}, {0, 3}, {2, 4}, {2, 5}}
	a := carouselSelect(nil, 0, order, nil)
	if a.Slot != 1 || a.Leader != 2 || a.Mode != "rr" {
		t.Fatal(a)
	}
	b := carouselSelect(history[:1], 0, order, voters)
	if b.Slot != 2 || b.Leader != 2 || b.At != 0 || !reflect.DeepEqual(b.Removed, []int{4}) {
		t.Fatal(b)
	}
	c := carouselSelect(history, 0, order, voters)
	if c.Slot != 6 || c.Leader != 1 || c.At != 1 || !reflect.DeepEqual(c.Removed, []int{2, 0}) || !reflect.DeepEqual(c.Pool, []int{3, 1, 5}) {
		t.Fatal(c)
	}
	d := carouselSelect(history, 1, order, nil)
	if d.Slot != 7 || d.Mode != "rr" || d.Leader != 6 {
		t.Fatal(d)
	}
	e := carouselSelect(history, 3, order, nil)
	if e.Slot != 9 || e.Leader != 0 {
		t.Fatal(e)
	}
	f := carouselSelect(history, 0, order, []int{0, 1, 2, 3, 6})
	if f.Leader != 3 || f.Mode != "endorsers" {
		t.Fatal(f)
	}
}
func TestCarouselRejectsMinority(t *testing.T) {
	defer func() {
		if recover() == nil {
			t.Fatal("accepted fewer than five endorsements")
		}
	}()
	carouselSelect([]carouselHead{{2, 1}}, 0, []int{0, 1, 2, 3, 4, 5, 6}, []int{0, 1, 2, 3, 3})
}

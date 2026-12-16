(define (problem prepare_bedroom_for_comfort_robot5)
  (:domain robot5)
  (:objects
    robot5 - robot
    bed - object
    pillows - object
    blankets - object
    bedroom - object
  )
  (:init
    (at robot5 bedroom)
    (inaction robot5)
    ; Assuming initial states for clarity:
    ; Bed is not made initially, hence no predicate for bed-made.
    ; Room is not tidy initially, hence no predicate for room-tidy.
  )
  (:goal
    (and
      (bed-made bed)
      (pillows-arranged pillows)
      (blankets-arranged blankets)
      (room-tidy bedroom)
    )
  )
)
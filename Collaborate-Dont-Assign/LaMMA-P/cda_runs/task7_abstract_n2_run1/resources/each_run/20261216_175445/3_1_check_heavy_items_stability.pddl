(define (problem check_heavy_items_stability)
  (:domain robot1)
  (:objects
    robot1 - robot
    fridge - object
    microwave - object
    sink - object
    stoveBurner - object
  )
  (:init
    (at robot1 fridge)
    (at-location fridge counterTop)
    (at-location microwave counterTop)
    (at-location sink counterTop)
    (at-location stoveBurner counterTop)
    (not (inaction robot1))
  )
  (:goal
    (and
      (checked-stability robot1 fridge)
      (checked-stability robot1 microwave)
      (checked-stability robot1 sink)
      (checked-stability robot1 stoveBurner)
    )
  )
)
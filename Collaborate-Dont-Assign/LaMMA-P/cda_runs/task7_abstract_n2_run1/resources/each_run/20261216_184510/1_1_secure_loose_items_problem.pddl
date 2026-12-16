(define (problem secure_loose_items_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    saltShaker - object
    soapBottle - object
    bowl - object
    countertop - object
    drawer - object
  )
  (:init
    (at robot1 countertop)
    (at-location saltShaker countertop)
    (at-location soapBottle countertop)
    (at-location bowl countertop)
    (inaction robot1)
  )
  (:goal
    (and
      (in-safe-location saltShaker)
      (in-safe-location soapBottle)
      (in-safe-location bowl)
    )
  )
)